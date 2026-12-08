"""Turn observed decision steps into factual explanations for chat."""

BRANCH_MEANINGS = {
    '属性文本与结构联合预测': '把属性文本表达和结构化商品信息一起用于预测',
    '类目专用预测': '使用针对特定类目的预测分支评估商品',
    '商品与店铺历史联合预测': '结合商品信息和截至上架时的店铺历史进行预测',
    '类目适用的综合预测': '对当前类目启用的综合预测分支',
    '相似商品预测': '利用模型识别的相似商品进行预测',
    '多模型联合预测': '融合多个模型的预测',
    '类目覆盖回退预测': '针对类目覆盖情况启用的回退预测',
    '分组放行门槛校正': '按当前商品所属分组调整放行门槛',
    '综合基础预测': '后续分支调整前的基础综合预测',
    '基础预测分组校正': '对基础预测进行分组调整',
    '前序决策结果融合': '将前面阶段保存的决策结果再次参与融合',
}


def decision_reading(analysis):
    explanation=analysis.get('explanation') or {}
    steps=explanation.get('steps') or []
    if not steps:
        return None
    admission=analysis['admission']
    final=float(admission['margin'])
    crossing=explanation.get('decisive_step') if final<0 else None
    factors=explanation.get('negative_factors' if final<0 else 'positive_factors',[])
    key=crossing or (factors[0] if factors else steps[-1])
    index=next(i for i,step in enumerate(steps) if step==key)
    later=steps[index+1:]
    reading={
        'decision':admission['decision'],
        'key_step':{k:key[k] for k in ('label','before','after','delta')},
        'key_step_meaning':BRANCH_MEANINGS.get(key['label'],'模型决策过程中的综合调整'),
        'final_margin':final,
        'later_net_change':final-float(key['after']),
        'later_positive_change':sum(float(s['delta']) for s in later if s['delta']>0),
        'later_negative_change':sum(float(s['delta']) for s in later if s['delta']<0),
        'earlier_positive_steps':[{k:s[k] for k in ('label','before','after','delta')}
                                  for s in steps[:index] if s['delta']>0],
        'step_meanings':{s['label']:BRANCH_MEANINGS.get(s['label'],'模型决策过程中的综合调整') for s in steps},
    }
    if crossing:
        reading['recovery_needed_after_key_step']=-float(key['after'])
        reading['remaining_gap_to_pass']=-final
    return reading


def reading_facts(reading):
    if not reading or 'remaining_gap_to_pass' not in reading:
        return []
    return [f"决策解读：关键下拉环节后，回到零门槛需要上拉 {reading['recovery_needed_after_key_step']:.6f}；"
            f"后续步骤净变化 {reading['later_net_change']:+.6f}；最终距离零门槛仍差 {reading['remaining_gap_to_pass']:.6f}。"]
