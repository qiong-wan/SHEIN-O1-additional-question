"""Assistant-only entry: reuse the sibling RARE model and export diagnostics."""
import os
import sys

sys.dont_write_bytecode = True
for variable in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
                 "BLIS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS", "NUMEXPR_NUM_THREADS",
                 "OMP_THREAD_LIMIT"):
    os.environ[variable] = "1"

import argparse
import json
from pathlib import Path

MODEL_ROOT = Path(__file__).resolve().parent.parent
if not (MODEL_ROOT / "predict.py").is_file():
    raise RuntimeError("Place the entire additional question folder inside the extracted main model directory.")
sys.path.insert(0, str(MODEL_ROOT))

import numpy as np
import pandas as pd

from baseline_model import validate_output
from features import read_csv
from legacy_predict import compose
from novel import fallback, merge
from decision_trace import DecisionTrace


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--details-out", type=Path, help="Optional companion JSON for the selection assistant")
    args = parser.parse_args()
    train = read_csv(args.data_dir / "train.csv")
    items = read_csv(args.data_dir / "test.csv")
    if "tier" in items:
        raise ValueError("Query labels must not enter prediction")
    package = MODEL_ROOT
    recipe = json.loads((package / "recipe.json").read_bytes())
    config = json.loads((package / "fallback_config.json").read_bytes())
    probabilities, route, _ = fallback(train, items, args.data_dir, config)
    with DecisionTrace(len(items)) as trace:
        rank, margin = trace.function(compose)(train, items, args.data_dir, recipe, return_components=True)
    if trace.current is None:
        trace.record(margin, '综合基础预测', 'base')
    main_rank, main_margin = rank.copy(), margin.copy()
    rank, margin = merge(items, rank, margin, probabilities, route)
    trace.record(margin, '类目覆盖回退预测', 'fallback')
    explanations = trace.explanations(margin)
    output = pd.DataFrame({
        "item_id": items.item_id,
        "score": rank,
        "decision": np.where(margin >= 0, "放行", "驳回"),
    })
    validate_output(items, output)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    output.to_csv(args.out, index=False, encoding="utf-8", float_format="%.10f",
                  lineterminator="\n")
    if args.details_out:
        from model_contract import write_details
        write_details(args.details_out, args.out, args.data_dir, package, train, items,
                      rank, margin, main_rank, main_margin, probabilities, route, explanations)


if __name__ == "__main__":
    main()
