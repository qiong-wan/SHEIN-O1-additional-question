import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd
import model_entry
from decision_trace import DecisionTrace, branch_label
import candidate_inference
import anchor_inference
import base_predict
import legacy_predict
import overlay


class TraceTests(unittest.TestCase):
    def test_labels_do_not_claim_feature_attribution(self):
        self.assertEqual(branch_label({'family':'text'}),'属性文本与结构联合预测')
        self.assertEqual(branch_label({'family':'expert','expert_key':'shop_main_cate'}),'类目专用预测')

    def test_trace_matches_original_through_overwrites_and_checkpoints(self):
        train=pd.DataFrame({'shop_id':['s'],'tier':['A']})
        items=pd.DataFrame({'shop_id':['s','new'],'shop_main_cate':['Beauty','Beauty'],'fulfillment_mode':['full','full']})
        base_rank=np.array([0.3,0.7]);base_margin=np.array([0.1,-0.05])
        cfg={'name':'text_test','family':'text','target':'class'}
        probabilities=np.array([[0.01,0.01,0.08,0.4,0.5],[0.2,0.3,0.2,0.2,0.1]])
        recipe={'anchor':{'base':{},'rank_routes':{},'decision_routes':{'Beauty':{'config':cfg,'weight':0.5,'threshold':0.5}}},'steps':[]}
        selection={'rules':[{'condition':{},'track':'decision','weight':0.25,'source':{'checkpoint':0}},
                            {'condition':{},'track':'rank','offset':0.1},
                            {'condition':{},'track':'decision','offset':-0.1}]}
        overlays={'rules':[{'condition':{},'track':'decision','config':cfg,'weight':0.6,'threshold':0.5},
                           {'condition':{},'track':'decision','config':None,'weight':0,'threshold':0.55}],
                  'post_rules':[{'condition':{},'track':'decision','config':cfg,'weight':0.1,'threshold':0.5}]}
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            (folder/'optimization.json').write_text(json.dumps(selection))
            (folder/'overlay.json').write_text(json.dumps(overlays))
            with patch.object(legacy_predict,'__file__',str(folder/'legacy_predict.py')), \
                 patch.object(base_predict,'__file__',str(folder/'base_predict.py')), \
                 patch.object(anchor_inference,'predict_components',side_effect=lambda *args:(base_rank.copy(),base_margin.copy())), \
                 patch.object(anchor_inference,'fit_predict',return_value=probabilities), \
                 patch.object(overlay,'fit_predict',return_value=probabilities):
                original=legacy_predict.compose
                expected=original(train,items,folder,recipe,return_components=True)
                with DecisionTrace(2) as trace:
                    actual=trace.function(original)(train,items,folder,recipe,return_components=True)
                np.testing.assert_array_equal(expected[0],actual[0])
                np.testing.assert_array_equal(expected[1],actual[1])
                self.assertIs(legacy_predict.compose,original)
                explanations=trace.explanations(actual[1])
                for e in explanations:
                    self.assertAlmostEqual(sum(s['delta'] for s in e['steps']),e['final_margin'])
                self.assertTrue(any(s['label']=='属性文本与结构联合预测' for s in explanations[0]['steps']))
                self.assertTrue(explanations[0]['decisive_step'])

    def test_candidate_base_and_group_adjustment(self):
        train=pd.DataFrame({'shop_id':['s'],'tier':['A']})
        items=pd.DataFrame({'item_id':['a','b'],'shop_id':['s','new'],'fulfillment_mode':['full','full']})
        selection={'family':'residual_ensemble','parts':[],'decision_parts':[],'mode_offsets':{'full':0.1}}
        with patch.object(candidate_inference,'predict_values',return_value=(np.array([.2,.8]),np.array([.05,.2]))), \
             patch.object(candidate_inference,'gates',return_value={}):
            original=candidate_inference.predict_components
            expected=original(train,items,Path('.'),selection)
            with DecisionTrace(2) as trace:
                actual=trace.function(original)(train,items,Path('.'),selection)
            np.testing.assert_array_equal(expected[1],actual[1])
            self.assertEqual(trace.explanations(actual[1])[0]['decisive_step']['label'],'基础预测分组校正')


if __name__=='__main__':unittest.main()
