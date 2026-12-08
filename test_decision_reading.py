import unittest
from decision_reading import decision_reading, reading_facts


class ReadingTests(unittest.TestCase):
    def test_recovery_includes_all_later_adjustments(self):
        steps=[{'label':'商品与店铺历史联合预测','before':0.0,'after':0.2,'delta':0.2},
               {'label':'属性文本与结构联合预测','before':0.2,'after':-0.4,'delta':-0.6},
               {'label':'分组放行门槛校正','before':-0.4,'after':-0.395,'delta':0.005},
               {'label':'类目适用的综合预测','before':-0.395,'after':-0.365,'delta':0.03}]
        a={'admission':{'decision':'驳回','margin':-0.365},
           'explanation':{'steps':steps,'decisive_step':steps[1],'negative_factors':[steps[1]]}}
        result=decision_reading(a)
        self.assertAlmostEqual(result['later_net_change'],0.035)
        self.assertAlmostEqual(result['recovery_needed_after_key_step'],0.4)
        self.assertAlmostEqual(result['remaining_gap_to_pass'],0.365)
        self.assertIn('一起',result['key_step_meaning'])
        self.assertIn('+0.035000',reading_facts(result)[0])

    def test_old_output_does_not_invent_detail(self):
        self.assertIsNone(decision_reading({'explanation':None}))


if __name__=='__main__':unittest.main()
