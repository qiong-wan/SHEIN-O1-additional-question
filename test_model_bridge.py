"""Checks for model/assistant contract and historical reference boundaries."""
import csv
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import server
import model_bridge as bridge

class ModelContractTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.data=self.root/'data';self.bundle=self.root/'bundle'
        self.data.mkdir();self.bundle.mkdir()
        self.write_csv(self.data/'train.csv',[{'item_id':'train','listing_batch':'B01','tier':'A'}])
        self.write_csv(self.data/'test.csv',[{'item_id':'low','listing_batch':'B02'},{'item_id':'high','listing_batch':'B02'}])
        self.write_csv(self.bundle/'prediction.csv',[{'item_id':'low','score':0.2,'decision':'放行'},{'item_id':'high','score':0.9,'decision':'驳回'}])
        self.document={'schema_version':'rare.prediction.v1','producer':'RARE','row_count':2,
            'csv_sha256':bridge.sha256(self.bundle/'prediction.csv'),
            'input_sha256':{name:bridge.sha256(self.data/name) for name in ['train.csv','test.csv']},'items':[]}
        for ident,score,margin in [('low',0.2,0.1),('high',0.9,-0.1)]:
            self.document['items'].append({'item_id':ident,'batch':'B02','cold_start':False,
                'ranking':{'score':score,'main_score':score,'objective':'trial_priority'},
                'admission':{'decision':'放行' if margin>=0 else '驳回','margin':margin,'main_margin':margin,'threshold':0},
                'routing':{'fallback_weight':0,'coverage':{},'fallback':None}})
        self.save()
    def tearDown(self):self.tmp.cleanup()
    def write_csv(self,path,rows):
        with path.open('w',encoding='utf-8',newline='') as stream:
            writer=csv.DictWriter(stream,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
    def save(self):
        (self.bundle/'details.json').write_text(json.dumps(self.document),encoding='utf-8')
    def test_ranking_score_does_not_determine_admission(self):
        _,predictions=bridge.validate_bundle(self.bundle,self.data)
        self.assertEqual(predictions['low']['decision'],'放行')
        self.assertEqual(predictions['high']['decision'],'驳回')
        self.assertEqual(predictions['high']['admission']['margin'],-0.1)
    def test_rejects_mismatched_data_or_output(self):
        with (self.data/'train.csv').open('a') as stream:stream.write('changed\n')
        with self.assertRaisesRegex(ValueError,'当前数据不匹配'):bridge.validate_bundle(self.bundle,self.data)
    def test_rejects_missing_rows_and_inconsistent_decision(self):
        self.document['items'][0]['admission']['margin']=-0.1;self.save()
        with self.assertRaisesRegex(ValueError,'放行决定'):bridge.validate_bundle(self.bundle,self.data)
        self.document['items'].pop();self.save()
        with self.assertRaisesRegex(ValueError,'完整覆盖'):bridge.validate_bundle(self.bundle,self.data)
    def test_checks_fallback_margin_fusion(self):
        item=self.document['items'][0]
        item['routing'].update(fallback_weight=0.5,fallback={'margin':0.3})
        item['admission'].update(main_margin=-0.1,margin=0.1)
        self.save();bridge.validate_bundle(self.bundle,self.data)
        item['admission']['main_margin']=0.4;self.save()
        with self.assertRaisesRegex(ValueError,'融合不一致'):bridge.validate_bundle(self.bundle,self.data)

    def test_explanation_must_follow_the_actual_margin(self):
        item=self.document['items'][0]
        item['explanation']={'final_margin':0.1,'steps':[{'before':0.0,'after':0.2,'delta':0.2},
                                                      {'before':0.2,'after':0.1,'delta':-0.1}]}
        self.save()
        _,predictions=bridge.validate_bundle(self.bundle,self.data)
        self.assertEqual(predictions['low']['explanation']['final_margin'],0.1)
        item['explanation']['steps'][1]['before']=0.4
        self.save()
        with self.assertRaisesRegex(ValueError,'路径不连续'):bridge.validate_bundle(self.bundle,self.data)

class ModelApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory()
        cls.patch=patch.object(server,'ARTIFACTS',Path(cls.tmp.name));cls.patch.start()
        cls.app=server.App()
    @classmethod
    def tearDownClass(cls):cls.patch.stop();cls.tmp.cleanup()
    def test_reference_is_distinguished_from_current_model(self):
        analysis=self.app.store.analysis('H-000005')
        self.assertEqual(analysis['provenance']['kind'],'baseline_reference')
        self.assertIsNone(analysis['admission']['margin'])
        self.assertEqual(analysis['ranking']['objective'],'reference')
    def test_missing_current_snapshot_is_not_backfilled(self):
        item=self.app.store.items['H-000004']
        shop=item['shop_id']
        older=[r for r in self.app.store.history[shop] if r['batch']<item['listing_batch']]
        with patch.dict(self.app.store.history,{shop:older}):
            self.assertIsNone(self.app.store.item_detail('H-000004')['history'])
    def test_background_failure_preserves_store_and_coalesces_requests(self):
        import threading,time
        started,release=threading.Event(),threading.Event()
        original=self.app.store
        def fail(*args):
            started.set();release.wait(3)
            raise ValueError('test model failure')
        with patch.object(server,'run_model',side_effect=fail) as run:
            first=self.app.start_model()
            self.assertTrue(started.wait(2))
            self.assertEqual(self.app.start_model()['id'],first['id'])
            release.set()
            deadline=time.monotonic()+3
            while self.app.model_status()['job']['state']=='running' and time.monotonic()<deadline:
                time.sleep(0.01)
            self.assertEqual(self.app.model_status()['job']['state'],'failed')
            self.assertIs(self.app.store,original)
            self.assertEqual(run.call_count,1)

    def test_prediction_tool_includes_admission_arithmetic(self):
        p=self.app.store.predictions['H-000004'].copy()
        p.update(origin_kind='main_model',model='RARE',admission={'decision':'放行','margin':0.125,'main_margin':0.125,'threshold':0},
                 routing={'fallback_weight':0,'coverage':{},'fallback':None})
        doc={'generated_at':'2026-12-08','training_batches':['B01','B02'],'query_batches':['B03'],'csv_sha256':'test'}
        with patch.dict(self.app.store.predictions,{'H-000004':p}),patch.object(self.app.store,'model_document',doc):
            session=self.app.session(self.app.new('H-000004')['id'])
            evidence=session.local_tool('inspect',scope='prediction')
            self.assertIn('最终放行边际 0.125000',evidence['text'])
            self.assertIn('大于或等于0放行',evidence['text'])
            self.assertNotIn('top3',evidence['text'])

    def test_explanation_is_available_in_analysis_and_citable_facts(self):
        p=self.app.store.predictions['H-000004'].copy()
        explanation={'summary':'属性文本与结构联合预测使边际转为驳回。',
                     'negative_factors':[{'label':'属性文本与结构联合预测','before':0.1,'after':-0.1,'delta':-0.2}],
                     'positive_factors':[]}
        p.update(origin_kind='main_model',model='RARE',admission={'decision':'驳回','margin':-0.1,'main_margin':-0.1,'threshold':0},
                 routing={'fallback_weight':0,'coverage':{},'fallback':None},explanation=explanation)
        doc={'generated_at':'2026-12-08','training_batches':['B01','B02'],'query_batches':['B03'],'csv_sha256':'test'}
        with patch.dict(self.app.store.predictions,{'H-000004':p}),patch.object(self.app.store,'model_document',doc):
            self.assertEqual(self.app.store.analysis('H-000004')['explanation'],explanation)
            session=self.app.session(self.app.new('H-000004')['id'])
            evidence=session.local_tool('inspect',scope='prediction')
            self.assertIn(explanation['summary'],evidence['text'])
            self.assertIn('下拉边际 0.200000',evidence['text'])

if __name__=='__main__':unittest.main()
