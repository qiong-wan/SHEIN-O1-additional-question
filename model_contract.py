"""Optional RARE inference diagnostics. The official CSV remains unchanged."""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path


def sha256(path):
    with Path(path).open('rb') as stream:
        value = hashlib.sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(block)
    return value.hexdigest()


def write_details(path, csv_path, data_dir, package, train, items, rank, margin,
                  main_rank, main_margin, probabilities, route, explanations=None):
    training_batches = sorted(train.listing_batch.unique().tolist())
    rows = []
    training_shops = set(train.shop_id)
    for i, item in enumerate(items.itertuples(index=False)):
        explanation = explanations[i] if explanations else None
        if explanation:
            for step in (explanation['steps'] + explanation['negative_factors'] + explanation['positive_factors'] +
                         ([explanation['decisive_step']] if explanation['decisive_step'] else [])):
                if 'condition' in step:
                    step['condition_fields'] = sorted(step.pop('condition'))
        weight = float(route['weight'][i])
        fallback = None
        if weight > 0 and probabilities is not None:
            p = [float(v) for v in probabilities[i]]
            positive = 12*p[0]+8*p[1]
            negative = 3*p[3]+4*p[4]
            fallback = {
                'probabilities': dict(zip(['S','A','B','C','D'], p)),
                'mapped_score': float((rank[i]-(1-weight)*main_rank[i])/weight),
                'expected_gain': 15*p[0]+7*p[1]+3*p[2]+p[3],
                'pass_loss': 2*p[2]+3*p[3]+4*p[4],
                'reject_loss': 12*p[0]+8*p[1]+2*p[2],
                'margin': positive/max(positive+negative, 1e-12)-0.5,
            }
        rows.append({
            'item_id': item.item_id, 'batch': item.listing_batch,
            'cold_start': item.shop_id not in training_shops,
            'ranking': {'score': float('%.10f' % rank[i]),
                        'main_score': float(main_rank[i]), 'objective': 'trial_priority'},
            'admission': {'decision': '放行' if margin[i] >= 0 else '驳回',
                          'margin': float(margin[i]), 'main_margin': float(main_margin[i]),
                          'threshold': 0.0, 'rule': 'margin >= 0'},
            'routing': {'fallback_weight': weight,
                        'coverage': {key: bool(route[key][i]) for key in
                                     ('leaf_new','main_new','uncovered','leaf_missing','main_missing')},
                        'fallback': fallback},
            'explanation': explanation,
        })
    code = {p.name: sha256(p) for p in sorted(package.iterdir())
            if p.is_file() and p.suffix in ('.py','.json')}
    document = {
        'schema_version': 'rare.prediction.v1', 'producer': 'RARE',
        'generated_at': datetime.now(timezone.utc).isoformat(),
        'training_batches': training_batches, 'training_rows': len(train),
        'query_batches': sorted(items.listing_batch.unique().tolist()),
        'row_count': len(rows), 'csv_sha256': sha256(csv_path),
        'input_sha256': {p.name: sha256(p) for p in sorted(data_dir.glob('*.csv'))},
        'code_sha256': code, 'items': rows,
        'adapter_sha256': {name: sha256(Path(__file__).parent/name)
                           for name in ('model_entry.py', 'model_contract.py', 'decision_trace.py')},
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, ensure_ascii=False, allow_nan=False, indent=2), encoding='utf-8')
