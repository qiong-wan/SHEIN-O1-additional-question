"""对话连续性、辅助工具相关性和归因来源的专项验证。"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import server

class ExplanationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original=server.ARTIFACTS
        cls.tmp=tempfile.TemporaryDirectory()
        server.ARTIFACTS=Path(cls.tmp.name)
        cls.app=server.App()
    @classmethod
    def tearDownClass(cls):
        server.ARTIFACTS=cls.original
        cls.tmp.cleanup()
    def test_followup_sees_prior_answer_excludes_calendar_and_wrong_model_attribution(self):
        s=self.app.session(self.app.new('H-000004')['id'])
        s.state['messages']=[{'role':'user','content':'店铺评分有疑虑'},
                             {'role':'assistant','content':'此前已说店铺评分4.0至4.5、历史商品数8。','claims':[]}]
        holiday=s.add_evidence('日历','example','英国银行假日。',kind='external',purpose='holidays')
        original=s.state['evidence'][0]['text']
        def response(session,instruction,context,stage):
            self.assertIn('历史商品数8',context['previous_answers'][-1]['text'])
            if stage=='plan':
                return {'answer_mode':'decision','evidence_ids':[holiday['id']],
                    'tools':[{'name':'holiday_calendar'},{'name':'exchange_rates'},
                             {'name':'web_search','purpose':'holidays'},{'name':'trend'}]}
            self.assertFalse(context['prediction_provenance']['attribution_matches_current'])
            text='\n'.join(e['text'] for e in context['evidence'])
            self.assertNotIn('top3',text)
            self.assertNotIn('英国银行假日',text)
            self.assertIn('需求指数',text)
            return {'summary':'类目需求下降，为放行判断提供了反向信号。','claims':[]}
        with patch.object(self.app.model,'complete',side_effect=response), patch.object(self.app.market_tools,'holiday_calendar') as calendar, patch.object(self.app.market_tools,'exchange_rates') as fx, patch.object(self.app.market_tools,'web_search') as search:
            result=self.app.chat(s,'能告诉我更多信息吗，我觉得你的说法不够有力')
        calendar.assert_not_called();fx.assert_not_called();search.assert_not_called()
        self.assertEqual([t['name'] for t in result['messages'][-1]['tools']],['trend','peer_compare'])
        self.assertEqual(s.state['evidence'][0]['text'],original)
        self.assertTrue(self.app.verify(s)['ok'])
    def test_unrelated_question_refused_without_tools_or_answer_generation(self):
        s=self.app.session(self.app.new('H-000004')['id'])
        s.state['messages']=[{'role':'user','content':'按重复铺货复核'},
            {'role':'assistant','content':'同款标记为0，维持放行。','claims':[]}]
        def response(session,instruction,context,stage):
            self.assertEqual(stage,'plan')
            return {'answer_mode':'general','tools':[{'name':'inspect'}],
                    'evidence_ids':[s.state['current_facts_id']]}
        with patch.object(self.app.model,'complete',side_effect=response), patch.object(s,'local_tool') as local:
            for question in ['告诉我为什么1+1=2','继续解释这个数学问题']:
                message=self.app.chat(s,question)['messages'][-1]
                self.assertEqual(message['answer_mode'],'general')
                self.assertEqual(message['content'],server.UNRELATED_REPLY)
                self.assertEqual(message['tools'],[])
                self.assertEqual(message['claims'],[])
        local.assert_not_called()

    def test_shop_comparison_deduplicates_and_excludes_future(self):
        from types import SimpleNamespace
        from collections import defaultdict
        item={'shop_id':'target','listing_batch':'B03','shop_main_cate':'Toys','score_band':'4.0-4.5'}
        rows=[dict(item,item_id='target')]
        for ident,shop,batch,band in [('a','a','B02','3.5-4.0'),('b','a','B02','3.5-4.0'),('c','a','B04','5.0-5.5'),('d','b','B03','4.0-4.5')]:
            rows.append(dict(item,item_id=ident,shop_id=shop,listing_batch=batch,score_band=band))
        histories=defaultdict(list,{'a':[{'batch':'B02','hit_rate_band':'20-25%'},{'batch':'B04','hit_rate_band':'90-95%'}], 'b':[{'batch':'B03','hit_rate_band':'50-55%'}]})
        s=self.app.session(self.app.new('H-000004')['id'])
        s.store=SimpleNamespace(items={r['item_id']:r for r in rows},history=histories,
            item_detail=lambda _:dict(item=item,history={'hit_rate_band':'50-55%'}))
        e=s.local_tool('shop_compare')
        self.assertIn('参照店铺2家',e['text'])
        self.assertEqual(e['text'].count('本店档位高于1家，与1家同档，低于0家'),2)

    def test_explicit_utility_and_relevant_followup_remain_available(self):
        self.assertEqual(server.utility_topics('查询英国节假日',[]),['holidays'])
        self.assertEqual(server.utility_topics('更多信息',[{'content':'查询英国节假日'}]),['holidays'])
        self.assertEqual(server.utility_topics('解释店铺评分',[{'content':'查询英国节假日'}]),[])
        self.assertTrue(server.relevant_utility({'name':'exchange_rates'},['exchange']))

    def test_detailed_followup_keeps_decision_evidence_without_forced_tools(self):
        s=self.app.session(self.app.new('H-000004')['id'])
        step={'label':'属性文本与结构联合预测','before':0.0,'after':-0.2,'delta':-0.2}
        analysis={'admission':{'decision':'驳回','margin':-0.2},
                  'explanation':{'steps':[step],'decisive_step':step,'negative_factors':[step]}}
        s.state['messages']=[{'role':'user','content':'为什么不放行'},
                             {'role':'assistant','content':'联合预测下拉。','claims':[]}]
        def response(session,instruction,context,stage):
            if stage=='plan':return {'answer_mode':'decision','tools':[]}
            self.assertAlmostEqual(context['decision_reading']['remaining_gap_to_pass'],0.2)
            self.assertIn(s.state['current_facts_id'],[e['id'] for e in context['evidence']])
            self.assertNotIn('上架当日店铺评分带','\n'.join(e['text'] for e in context['evidence']))
            self.assertIn('previous_answers',context)
            return {'summary':'该联合预测仍低于放行门槛。','claims':[]}
        with patch.object(self.app.store,'analysis',return_value=analysis), \
             patch.object(self.app.model,'complete',side_effect=response), \
             patch.object(s,'local_tool') as local:
            self.app.chat(s,'请告诉我更多信息，我觉得不够有力')
        local.assert_not_called()

if __name__=='__main__':unittest.main()
