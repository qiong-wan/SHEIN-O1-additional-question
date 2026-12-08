"""本轮市场观察的专项验证，不调用付费服务。"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
import server

class MarketResearchTests(unittest.TestCase):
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
    def session(self):
        return self.app.session(self.app.new('H-000005','GB')['id'])
    def test_retail_excludes_products_sales_and_duplicate_tracking(self):
        s=self.session()
        rows=[{'title':'Single product','url':'https://www.sephora.co.uk/p/lipstick','summary':'A lipstick in red.'},
              {'title':'Shop ranking','url':'https://www.similarweb.com/ranking','summary':'Annual GMV and sales'},
              {'title':'Makeup','url':'https://www.boots.com/beauty/makeup?utm_source=a','summary':'Foundation, blush, bronzer and setting spray.'},
              {'title':'Makeup duplicate','url':'https://www.boots.com/beauty/makeup?utm_source=b','summary':'Duplicate tracking URL.'}]
        response=Mock(status_code=200)
        response.json.return_value={'results':rows}
        with patch('market_tools.requests.post',return_value=response) as post:
            evidence=self.app.market_tools.research(s,'retail_observe',focus='makeup')
        external=[e for e in evidence if e['kind']=='external']
        self.assertEqual(len(external),1)
        self.assertEqual(external[0]['title'],'Makeup')
        self.assertEqual(external[0]['retrieval_method'],'search_summary')
        self.assertIn('query',external[0])
        for call in post.call_args_list:
            self.assertNotIn(s.state['item_id'],call.kwargs['json']['query'])
        self.assertTrue(self.app.verify(s)['ok'])
    def test_social_empty_is_recorded_and_private_topic_not_sent(self):
        s=self.session()
        response=Mock(status_code=200)
        response.json.return_value={'results':[]}
        with patch('market_tools.shutil.which',return_value=None), patch('market_tools.requests.post',return_value=response) as post:
            evidence=self.app.market_tools.research(s,'social_trends',focus='通勤妆容',platform='xiaohongshu')
            self.assertEqual(evidence[0]['kind'],'gap')
            self.assertEqual(evidence[0]['source_group'],'小红书')
            self.assertIn('site:xiaohongshu.com',post.call_args.kwargs['json']['query'])
            post.reset_mock()
            with self.assertRaises(ValueError):
                self.app.market_tools.research(s,'social_trends',focus='H-000005')
            post.assert_not_called()
    def test_public_social_removes_author_and_sharing_identity(self):
        import json
        from market_tools import public_social_search
        item={'title':'通勤妆容 - 小红书','url':'https://www.xiaohongshu.com/explore/abc?appuid=personal&xsec_token=secret',
              'author':'示例用户 关注','text':'示例用户 关注\n通勤妆容\n低饱和眼影适合通勤。\n加载中','published_at':None}
        process=Mock(stdout=json.dumps({'ok':True,'items':[item]}))
        with patch('market_tools.shutil.which',return_value='agent-reach'), patch('market_tools.subprocess.run',return_value=process):
            rows=public_social_search('xiaohongshu','通勤妆容')
        self.assertNotIn('?',rows[0]['url'])
        self.assertNotIn('示例用户',rows[0]['summary'])
        self.assertNotIn('author',rows[0])
        self.assertIn('低饱和眼影',rows[0]['summary'])

    def test_explicit_query_and_grounded_observations(self):
        s=self.session()
        evidence=s.add_evidence('Pinterest','https://business.pinterest.com/test','Dark romantic makeup +160%. September 2024 to August 2025.',kind='external',market_channel='social_trends')
        valid={'channel':'social_trends','evidence_id':evidence['id'],'quote':'Dark romantic makeup +160%.','period_quote':'September 2024 to August 2025.','title':'暗黑浪漫妆','reading':'全球搜索增长160%。','application':'可测试烟熏妆内容。'}
        invalid={**valid,'period_quote':'September 2025 to August 2026.'}
        output={'summary':'暗黑浪漫妆受到关注。','claims':[],'observations':[valid,invalid]}
        with patch.object(self.app.market_tools,'research',return_value=[evidence]) as research, patch.object(self.app.model,'complete',return_value=output) as model:
            result=self.app.chat(s,'查询社媒风格',{'channel':'social_trends','focus':'makeup','platform':'pinterest'})
        self.assertEqual([c.args[3] for c in model.call_args_list],['answer','edit'])
        self.assertEqual(research.call_args.kwargs['platform'],'pinterest')
        self.assertEqual(len(result['messages'][-1]['observations']),1)
        self.assertEqual(result['messages'][-1]['observations'][0]['period_quote'],valid['period_quote'])
        self.assertNotIn('current_prediction',model.call_args_list[0].args[2])

if __name__=='__main__':unittest.main()
