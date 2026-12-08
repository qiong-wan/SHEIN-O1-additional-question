"""针对资料包边界与人工例外的必要验证，不调用付费模型。"""
import tempfile
import unittest
from pathlib import Path
import server


class AppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = server.ARTIFACTS
        cls.tmp = tempfile.TemporaryDirectory()
        server.ARTIFACTS = Path(cls.tmp.name)
        cls.app = server.App()

    @classmethod
    def tearDownClass(cls):
        server.ARTIFACTS = cls.original
        cls.tmp.cleanup()

    def session(self):
        value = self.app.new(self.app.store.cases[0])
        return self.app.session(value['id'])

    def test_time_cutoff_and_no_truth(self):
        for item_id in self.app.store.cases:
            detail = self.app.store.item_detail(item_id)
            self.assertNotIn('tier',detail['item'])
            self.assertTrue(all(r['batch']<=detail['item']['listing_batch'] for r in detail['trend']))
            if detail['history']:
                self.assertLessEqual(detail['history']['batch'],detail['item']['listing_batch'])

    def test_archived_predictions_and_current_result_are_separate(self):
        import csv, json
        from model_bridge import sha256
        count=0
        for record in json.loads((server.ROOT/'predictions'/'manifest.json').read_text(encoding='utf-8')):
            path=server.ROOT/record['file']
            self.assertEqual(sha256(path),record['sha256'])
            with path.open(encoding='utf-8-sig',newline='') as stream:
                for row in csv.DictReader(stream):
                    count+=1
                    prediction=self.app.store.predictions[row['item_id']]
                    if prediction['origin_kind']=='archived_prediction':
                        self.assertEqual(prediction['score'],float(row['score']))
                        self.assertEqual(prediction['decision'],row['decision'])
        self.assertEqual(count,13966)
        item=next(r for r in self.app.store.items.values() if r['source']!='train.csv')
        self.assertIsNone(self.app.store.item_detail(item['item_id'])['baseline'])
        s=self.app.session(self.app.new(item['item_id'])['id'])
        self.assertIn('试销排序分',s.internal_facts())

    def test_full_catalogue_and_decision_filter(self):
        all_items=self.app.store.catalogue()
        self.assertEqual(all_items['total'],23000)
        counts=[]
        for decision in ('放行','驳回'):
            data=self.app.store.catalogue(mode=decision)
            counts.append(data['total'])
            self.assertTrue(all(i['verdict']==decision for i in data['items']))
            self.assertTrue(all('disagreement' not in i for i in data['items']))
        self.assertEqual(sum(counts),23000)
        self.assertEqual(len(self.app.store.catalogue(page=767)['items']),20)

    def test_previous_session_uses_current_facts_without_changing_audit(self):
        s=self.session()
        s.state.pop('presentation_version')
        s.state['messages']=[{'role':'assistant','content':'旧回答'}]
        s.save()
        old_snapshot=(s.directory/'snapshots'/'E001.txt').read_bytes()
        old_events=(s.directory/'events.jsonl').read_text(encoding='utf-8')
        loaded=server.Session(self.app.store,session_id=s.id)
        view=self.app.view(loaded)
        self.assertEqual(view['messages'],[])
        self.assertEqual(view['evidence'][0]['id'],'E002')
        self.assertEqual(old_snapshot,(s.directory/'snapshots'/'E001.txt').read_bytes())
        self.assertTrue((s.directory/'events.jsonl').read_text(encoding='utf-8').startswith(old_events))
        self.assertTrue(self.app.verify(loaded)['ok'])

    def test_private_attributes_and_identifiers(self):
        raw = next(r['attr_vals'] for r in self.app.store.items.values() if len(r['attr_vals'].split('；'))>3)
        with self.assertRaises(ValueError):
            self.app.store.safe_question('请分析：'+raw)
        self.assertNotIn('H-003183',self.app.store.safe_question('检查 H-003183 的店铺评分'))

    def test_post_listing_results_block_without_model(self):
        s=self.session()
        result=self.app.chat(s,'查询这件商品上架后的真实销量')
        self.assertEqual(result['metrics']['calls'],0)
        self.assertIn('不能反查',result['messages'][-1]['content'])

    def test_history_is_not_live_override(self):
        s=self.session()
        result=s.local_tool('history')
        self.assertEqual(result['kind'],'historical')
        self.assertIn('人工最终放行',result['text'])
        self.assertEqual(s.state['overrides'],[])
        payload={'confirmed':True,'operator':'测试','decision':'放行','reason_code':'R12',
                 'reason':'仅用于验证引用边界','evidence_ids':[result['id']]}
        with self.assertRaises(ValueError):
            self.app.override(s,payload)

    def test_override_requires_confirmation_and_appends(self):
        s=self.session()
        payload={'operator':'自动化验证（非真实运营）','decision':'放行','reason_code':'R12',
                 'reason':'测试夹具：验证追加记录','evidence_ids':['E001']}
        with self.assertRaises(ValueError):
            self.app.override(s,payload)
        payload['confirmed']=True
        self.app.override(s,payload)
        payload['decision']='驳回'
        result=self.app.override(s,payload)
        self.assertEqual([r['decision'] for r in result['overrides']],['放行','驳回'])
        self.assertEqual(result['overrides'][1]['previous_human_decision'],'放行')
        self.assertEqual(result['overrides'][0]['original_baseline'],'驳回')

    def test_snapshot_tamper_detected(self):
        s=self.session()
        self.assertTrue(self.app.verify(s)['ok'])
        (s.directory/'snapshots'/'E001.txt').write_text('修改后的内容',encoding='utf-8')
        self.assertFalse(self.app.verify(s)['ok'])

    def test_reload_persists_messages(self):
        s=self.session()
        self.app.chat(s,'查询这件商品上架后的真实销量')
        loaded=server.Session(self.app.store,session_id=s.id)
        self.assertEqual(loaded.state['messages'],s.state['messages'])
        self.assertTrue(self.app.verify(loaded)['ok'])

    def test_shop_history_question_does_not_load_human_review(self):
        from unittest.mock import patch
        s=self.session()
        def response(session,instruction,context,stage):
            if stage=='plan':
                return {'tools':[{'name':'history'},{'name':'inspect'}]}
            return {'summary':'核对店铺快照','claims':[],'next_action':''}
        with patch.object(self.app.model,'complete',side_effect=response):
            result=self.app.chat(s,'店铺历史样本充分吗？')
        self.assertNotIn('historical',[e['kind'] for e in result['evidence']])
        self.assertEqual(result['overrides'],[])

    def test_shop_question_preserves_model_answer(self):
        from unittest.mock import patch
        s=self.app.session(self.app.new('H-008854')['id'])
        answer='该店累计商品5件，处于业务积累初期；类目需求指数从38.3上升到40.8。'
        def response(session,instruction,context,stage):
            if stage=='plan':
                return {'answer_mode':'focused','tools':[{'name':'inspect','scope':'shop'},{'name':'trend'}]}
            self.assertNotIn('current_prediction',context)
            self.assertNotIn('商品结论',''.join(e['text'] for e in context['evidence']))
            self.assertIn('累计商品数 5',''.join(e['text'] for e in context['evidence']))
            return {'summary':answer,'claims':[]}
        with patch.object(self.app.model,'complete',side_effect=response):
            result=self.app.chat(s,'请分析这个店的评分和历史表现')
        self.assertEqual(result['messages'][-1]['content'],answer)
        self.assertEqual(result['advice']['current'],'放行')

    def test_answer_mode_follows_intent_instead_of_tool_combination(self):
        from unittest.mock import patch
        for mode,question in [('focused','查询类似商品市场表现'),('decision','结合市场表现判断是否放行')]:
            with self.subTest(mode=mode):
                s=self.app.session(self.app.new('H-000001')['id'])
                external=s.add_evidence('市场表现','https://example.com/market','英国美妆市场需求增长。',kind='external')
                def response(session,instruction,context,stage):
                    if stage=='plan':
                        return {'answer_mode':mode,'tools':[{'name':'peer_compare'},{'name':'web_search','purpose':'trend'}, {'name':'web_search','purpose':'trend'}]}
                    self.assertEqual(context['answer_mode'],mode)
                    self.assertEqual('current_prediction' in context,mode=='decision')
                    refs=[e['id'] for e in context['evidence']]
                    self.assertEqual(s.state['current_facts_id'] in refs,mode=='decision')
                    self.assertIn(external['id'],refs)
                    self.assertTrue(any(e['title']=='同类商品比较' for e in context['evidence']))
                    return {'summary':'英国美妆市场需求增长。','claims':[]}
                with patch.object(self.app.model,'complete',side_effect=response), patch.object(self.app.market_tools,'web_search',return_value=[external]) as search:
                    self.app.chat(s,question)
                self.assertEqual(search.call_count,1)

    def test_focused_answer_uses_only_requested_market_evidence(self):
        from unittest.mock import patch
        s=self.session()
        rate=s.add_evidence('汇率','https://api.frankfurter.dev','1 USD = 6.6706 CNY。',kind='external')
        def response(session,instruction,context,stage):
            if stage=='plan':
                return {'tools':[{'name':'exchange_rates'}]}
            self.assertEqual(context['answer_mode'],'focused')
            self.assertNotIn('current_prediction',context)
            self.assertEqual([e['id'] for e in context['evidence']],[rate['id']])
            return {'summary':'1美元兑6.6706人民币。','claims':[]}
        with patch.object(self.app.model,'complete',side_effect=response), patch.object(self.app.market_tools,'exchange_rates',return_value=rate):
            self.app.chat(s,'查询美元参考汇率')

    def test_cargo_search_filters_passenger_drafts_and_nonofficial_sources(self):
        from unittest.mock import patch,Mock
        s=self.session()
        results=[
            {'title':'旅客行李规定','url':'https://www.caac.gov.cn/passenger','summary':'锂电池航空运输行李规定'},
            {'title':'货运规定','url':'https://example.com/cargo','summary':'货物运输要求'},
            {'title':'测试规范','url':'http://www.caac.gov.cn/HDJL/YJZJ/draft.pdf','summary':'锂电池航空运输要求'},
            {'title':'航空运输规定','url':'http://www.caac.gov.cn/cargo','summary':'托运人应当遵守锂电池货物运输要求。'},
        ]
        with patch('market_tools.requests.post',return_value=Mock(status_code=200,json=lambda:{'results':results})) as post:
            evidence=self.app.market_tools.web_search(s,'battery',market='CN')
        self.assertEqual([e['source'] for e in evidence],['http://www.caac.gov.cn/cargo'])
        self.assertEqual(evidence[0]['retrieval_method'],'search_summary')
        self.assertNotIn(s.state['item_id'],post.call_args.kwargs['json']['query'])

    def test_search_focus_and_duplicate_sources(self):
        from unittest.mock import patch,Mock
        s=self.session()
        results=[{'title':'市场报告','url':'https://example.com/report#one','summary':'公开市场销售增长报告。'},
                 {'title':'同一报告','url':'https://example.com/report#two','summary':'公开市场销售增长报告。'}]
        with patch('market_tools.requests.post',return_value=Mock(status_code=200,json=lambda:{'results':results})) as post:
            evidence=self.app.market_tools.web_search(s,'trend',market='GB',focus='cosmetics retail sales growth')
            self.assertIn('cosmetics retail sales growth',post.call_args.kwargs['json']['query'])
            self.assertEqual(len(evidence),1)
            self.app.market_tools.web_search(s,'trend',focus='H-000001 price 123')
            self.assertNotIn('H-000001',post.call_args.kwargs['json']['query'])

    def test_followup_reuses_evidence_without_search(self):
        from unittest.mock import patch
        s=self.session()
        market=s.add_evidence('市场趋势','https://example.com/trend','品类市场需求同比增长。',kind='external',purpose='trend')
        historical=s.local_tool('history')
        def response(session,instruction,context,stage):
            if stage=='plan':
                self.assertIn(market['id'],[e['id'] for e in context['available_evidence']])
                return {'answer_mode':'focused','evidence_ids':[market['id'],historical['id'],'E999'],'tools':[]}
            self.assertEqual([e['id'] for e in context['evidence']],[market['id']])
            return {'summary':'该品类市场需求增长。','claims':[]}
        with patch.object(self.app.model,'complete',side_effect=response), patch.object(self.app.market_tools,'web_search') as search:
            self.app.chat(s,'刚才的市场趋势意味着什么？')
        search.assert_not_called()

    def test_legacy_fact_commentary_is_not_sent_as_evidence(self):
        from unittest.mock import patch
        s=self.app.session(self.app.new('H-000005','CN')['id'])
        self.assertNotIn('判断侧重',s.internal_facts())
        old=s.add_evidence('旧商品快照','train.csv',s.internal_facts()+'\n该店为新店，选品判断侧重商品特征与类目需求。')
        original=old['text']
        def response(session,instruction,context,stage):
            if stage=='plan':
                return {'answer_mode':'decision','evidence_ids':[old['id']],'tools':[]}
            text='\n'.join(e['text'] for e in context['evidence'])
            self.assertNotIn('判断侧重',text)
            self.assertIn('累计商品数 0',text)
            self.assertIn('4.5-5.0',text)
            return {'summary':'模型分析得分0.2813，结论为驳回。','claims':[]}
        with patch.object(self.app.model,'complete',side_effect=response):
            self.app.chat(s,'解释当前判断')
        self.assertEqual(old['text'],original)
        self.assertTrue(self.app.verify(s)['ok'])

    def test_only_edited_answer_is_published_and_citations_checked(self):
        from unittest.mock import patch
        s=self.session()
        stages=[]
        def response(session,instruction,context,stage):
            stages.append(stage)
            if stage=='plan':
                return {'answer_mode':'decision','tools':[{'name':'inspect'}]}
            if stage=='answer':
                return {'summary':'没有历史评分样本，不能作为支撑。','claims':[]}
            self.assertIn('没有历史评分样本',context['draft']['summary'])
            return {'summary':'店铺评分与商品分析分别见记录。','claims':[
                {'type':'fact','text':'缺少交易样本','quote':'伪造的原文不存在于实际证据','citations':['E001']}]}
        with patch.object(self.app.model,'complete',side_effect=response):
            result=self.app.chat(s,'解释当前结果')
        self.assertEqual(stages,['plan','answer','edit'])
        self.assertEqual(result['messages'][-1]['content'],'店铺评分与商品分析分别见记录。')
        self.assertEqual(result['messages'][-1]['claims'][0]['type'],'gap')



if __name__=='__main__':
    unittest.main()
