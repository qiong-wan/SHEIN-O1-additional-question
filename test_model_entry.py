"""Check the relocated adapter against the official entry without fitting models."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import model_entry as entry
import numpy as np
import pandas as pd


class EntryTests(unittest.TestCase):
    def test_csv_matches_official_entry_and_details_capture_same_run(self):
        spec = importlib.util.spec_from_file_location('official_predict', entry.MODEL_ROOT/'predict.py')
        official = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(official)
        train = pd.DataFrame([{'item_id':'old','shop_id':'shop','listing_batch':'B05','tier':'A'}])
        items = pd.DataFrame([
            {'item_id':'new1','shop_id':'shop','listing_batch':'B07','shop_main_cate':'Beauty'},
            {'item_id':'new2','shop_id':'new-shop','listing_batch':'B07','shop_main_cate':'Beauty'},
        ])
        rank, margin = np.array([0.8,0.2]), np.array([-0.1,0.1])
        probabilities = np.array([[0.1,0.2,0.2,0.4,0.1],[0.3,0.3,0.2,0.1,0.1]])
        route = {key:np.array([False,False]) for key in
                 ('leaf_new','main_new','uncovered','leaf_missing','main_missing')}
        route.update(weight=np.array([0.0,0.5]),leaf_new=np.array([False,True]))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            train.to_csv(root/'train.csv',index=False)
            items.to_csv(root/'test.csv',index=False)
            for module,name in ((official,'official'),(entry,'assistant')):
                args = ['entry','--data-dir',str(root),'--out',str(root/(name+'.csv'))]
                if module is entry:
                    args += ['--details-out',str(root/'details.json')]
                with patch.object(module,'compose',return_value=(rank.copy(),margin.copy())), \
                     patch.object(module,'fallback',return_value=(probabilities,route,{})), \
                     patch.object(sys,'argv',args):
                    module.main()
            self.assertEqual((root/'official.csv').read_bytes(),(root/'assistant.csv').read_bytes())
            document=json.loads((root/'details.json').read_text(encoding='utf-8'))
            self.assertEqual(document['query_batches'],['B07'])
            self.assertEqual(document['items'][0]['admission']['decision'],'驳回')
            self.assertEqual(document['items'][0]['ranking']['score'],0.8)
            self.assertAlmostEqual(document['items'][1]['admission']['margin'],0.05+0.5*(6/6.7-0.5))
            self.assertTrue(document['items'][1]['cold_start'])
            self.assertEqual(set(document['adapter_sha256']),{'model_entry.py','model_contract.py','decision_trace.py'})


if __name__=='__main__':
    unittest.main()
