"""生成真实 API 交互，不冒充人工用户、不提交虚构人工决定。"""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import time
from server import App, ARTIFACTS, ROOT, encoded, now


def run():
    app=App()
    selected=[]
    categories=set()
    for item_id in app.store.cases:
        review=app.store.reviews[item_id]
        category=app.store.items[item_id]['shop_main_cate']
        if review['machine_verdict']!=review['human_verdict'] and category not in categories:
            selected.append(item_id)
            categories.add(category)
        if len(selected)==5:
            break
    questions=[
        '请综合分析这件商品，解释基线建议，并检索英国目标市场的公开规则。',
        '我认为这个品被误判，按【重复铺货】再看一遍；不能因为没有同款证据就直接驳回。',
        '请展示这件商品在资料包里的历史人审分歧和原始备注，说明人工怎样推翻原基线；只作历史复盘，不写入当前人工决定。',
    ]
    followups=[
        '这个店的评分我有疑虑，历史样本充分吗？',
        '这个风格在目标市场最近有多热？请实际检索，不要把一般零售统计当成风格热度。',
        '请解释错杀爆品的代价，能直接把这个基线分当成概率吗？',
        '上架之前的类目需求在上升吗？只看截止批次的数据。',
        '按 R11 合规文案再检查一次，现有证据能认定违规吗？',
    ]
    def case(index,item_id):
        initial=app.new(item_id,actor='scripted_acceptance_real_api')
        s=app.session(initial['id'])
        for question in questions+[followups[index]]:
            app.chat(s,question)
            print(f'{index+1}/5 {item_id} turn={len(s.state["messages"])//2}',flush=True)
        state=app.view(s)
        return {'session_id':s.id,'item_id':item_id,'category':app.store.items[item_id]['shop_main_cate'],
                'turns':len(state['messages'])//2,'metrics':state['metrics'],
                'history_evidence':sum(e['kind']=='historical' for e in state['evidence']),
                'external_evidence':sum(e['kind']=='external' for e in state['evidence']),
                'current_human_overrides':len(state['overrides']),
                'errors':[m['content'] for m in state['messages'] if m['role']=='assistant' and '未完成' in m['content']],
                'verified':app.verify(s),'url':f'http://127.0.0.1:8765/#{s.id}'}
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures=[pool.submit(case,i,k) for i,k in enumerate(selected)]
        results=[f.result() for f in futures]
    report={'created_at':now(),'model':'deepseek-flash','actor':'scripted_acceptance_real_api',
            'description':'20条实际模型/API交互；5条翻案追问引用资料包真实历史人审，非20位真人操作，非5次新人工改判。',
            'sessions':results,'total_turns':sum(r['turns'] for r in results),
            'historical_reversals':sum(bool(r['history_evidence']) for r in results),
            'model_calls':sum(r['metrics']['calls'] for r in results),
            'tokens':sum(r['metrics']['tokens'] for r in results),
            'cost_usd_estimate':sum(r['metrics']['cost_usd_estimate'] for r in results)}
    ARTIFACTS.mkdir(exist_ok=True)
    (ARTIFACTS/'acceptance_report.json').write_text(encoded(report),encoding='utf-8')
    print(encoded(report),flush=True)


if __name__=='__main__':
    run()
