"""Run the sibling offline model and validate its assistant-facing contract."""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import uuid

ROOT = Path(__file__).resolve().parent
MODEL_ROOT = ROOT.parent
INPUT_FILES = ('train.csv','shop.csv','shop_hist_monthly.csv','category_trend.csv',
               'cost_matrix.csv','baseline_scores.csv','audit_reason_dict.csv','human_review_sample.csv')


def sha256(path):
    value = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024*1024), b''):
            value.update(block)
    return value.hexdigest()


def read_rows(path):
    data = Path(path).read_bytes()
    encodings=('utf-32',) if data.startswith((b'\xff\xfe\x00\x00',b'\x00\x00\xfe\xff')) else ('utf-16',) if data.startswith((b'\xff\xfe',b'\xfe\xff')) else ('utf-8-sig','gb18030')
    for encoding in encodings:
        try:
            return list(csv.DictReader(io.StringIO(data.decode(encoding))))
        except UnicodeError:
            continue
    raise ValueError('无法读取 CSV：'+Path(path).name)


def default_python():
    configured = os.environ.get('MODEL_PYTHON')
    if configured:
        return configured
    conda = Path(sys.executable).parent/'envs'/'SHEIN'/'python.exe'
    return str(conda) if conda.exists() else sys.executable


def validate_bundle(folder, data_dir):
    folder, data_dir = Path(folder), Path(data_dir)
    document = json.loads((folder/'details.json').read_text(encoding='utf-8'))
    if document.get('schema_version') != 'rare.prediction.v1' or document.get('producer') != 'RARE':
        raise ValueError('不支持的主体模型接口版本')
    if document.get('csv_sha256') != sha256(folder/'prediction.csv'):
        raise ValueError('预测 CSV 与诊断文件不匹配')
    hashes = document.get('source_sha256',document.get('input_sha256',{}))
    if not {'train.csv','test.csv'} <= hashes.keys():
        raise ValueError('缺少训练与查询输入摘要')
    for name,value in hashes.items():
        if Path(name).name != name or name not in (*INPUT_FILES,'test.csv'):
            raise ValueError('无效的输入文件名称')
        path = data_dir/name
        if name == 'test.csv' and not path.exists():
            path = data_dir/'test_public.csv'
        if not path.exists() or sha256(path) != value:
            raise ValueError('主体预测与当前数据不匹配：'+name)
    rows = read_rows(folder/'prediction.csv')
    test_path = data_dir/'test.csv' if (data_dir/'test.csv').exists() else data_dir/'test_public.csv'
    query = read_rows(test_path)
    expected = {r['item_id']:r for r in query}
    diagnostics = document.get('items',[])
    if len(expected)!=len(query) or len(rows)!=len(expected) or len(diagnostics)!=len(expected):
        raise ValueError('主体结果未完整覆盖查询商品')
    if document.get('row_count')!=len(rows):
        raise ValueError('主体结果行数不一致')
    details = {r['item_id']:r for r in diagnostics}
    if len(details)!=len(diagnostics) or set(details)!=set(expected) or {r['item_id'] for r in rows}!=set(expected):
        raise ValueError('主体结果含重复、缺失或额外商品')
    revision=document['csv_sha256']+':'+sha256(folder/'details.json')
    predictions = {}
    for row in rows:
        item = details[row['item_id']]
        score = float(row['score'])
        admission, ranking, routing = item['admission'], item['ranking'], item['routing']
        margin, weight = float(admission['margin']), float(routing['fallback_weight'])
        if not all(math.isfinite(v) for v in (score,margin,weight,float(ranking['main_score']),float(admission['main_margin']))):
            raise ValueError('主体结果含非有限数值')
        if not 0<=score<=1 or not 0<=weight<=1 or not math.isclose(score,ranking['score'],abs_tol=1e-10):
            raise ValueError('主体排序分或回退权重不正确')
        if admission.get('threshold')!=0 or admission['decision']!=row['decision'] or row['decision']!=('放行' if margin>=0 else '驳回'):
            raise ValueError('放行决定与放行边际不一致')
        if item['batch']!=expected[row['item_id']]['listing_batch']:
            raise ValueError('主体结果上架批次不匹配')
        fallback=routing.get('fallback')
        if weight>0 and fallback is None:
            raise ValueError('触发回退时缺少回退诊断')
        effective = ((1-weight)*admission['main_margin']+weight*fallback['margin']) if fallback else admission['main_margin']
        if not math.isclose(margin,effective,abs_tol=1e-10):
            raise ValueError('主体决策边际融合不一致')
        explanation=item.get('explanation')
        if explanation:
            cursor=0.0
            for step in explanation['steps']:
                values=[float(step[k]) for k in ('before','after','delta')]
                if not all(math.isfinite(v) for v in values) or not math.isclose(cursor,values[0],abs_tol=1e-9) or not math.isclose(values[1]-values[0],values[2],abs_tol=1e-9):
                    raise ValueError('决策解释路径不连续')
                cursor=values[1]
            if not math.isclose(cursor,margin,abs_tol=1e-9) or not math.isclose(explanation['final_margin'],margin,abs_tol=1e-9):
                raise ValueError('决策解释与最终边际不一致')
        predictions[row['item_id']] = {
            'score':score,'decision':row['decision'],'model':'RARE','source':'主体模型 / prediction.csv',
            'batch':item['batch'],'origin_kind':'main_model','ranking':ranking,'admission':admission,
            'routing':routing,'cold_start':item['cold_start'],
            'explanation':explanation,
            'revision':revision,
        }
    return document, predictions


def load_active(prediction_dir, data_dir):
    prediction_dir = Path(prediction_dir)
    pointer = prediction_dir/'active.json'
    if not pointer.exists():
        return None, {}
    relative = json.loads(pointer.read_text(encoding='utf-8'))['bundle']
    folder = (prediction_dir/relative).resolve()
    if prediction_dir.resolve() not in folder.parents:
        raise ValueError('主体结果目录无效')
    return validate_bundle(folder,data_dir)


def run_model(data_dir, prediction_dir, work_dir, python=None, progress=None):
    data_dir, prediction_dir, work_dir = Path(data_dir).resolve(), Path(prediction_dir).resolve(), Path(work_dir).resolve()
    run_id=uuid.uuid4().hex
    prepared=work_dir/run_id/'input'
    prepared.mkdir(parents=True)
    test_path=data_dir/'test.csv' if (data_dir/'test.csv').exists() else data_dir/'test_public.csv'
    train, query = read_rows(data_dir/'train.csv'), read_rows(test_path)
    if not train or not query or 'tier' in query[0]:
        raise ValueError('查询商品须为非空、无标签的 test.csv 或 test_public.csv')
    batch=lambda value:int(value.removeprefix('B'))
    if max(batch(r['listing_batch']) for r in train)>=min(batch(r['listing_batch']) for r in query):
        raise ValueError('主体训练批次须早于查询批次')
    until=max(batch(r['listing_batch']) for r in query)
    train_ids={r['item_id'] for r in train}
    for name in INPUT_FILES:
        if (data_dir/name).exists():
            rows=read_rows(data_dir/name)
            if name in ('shop_hist_monthly.csv','category_trend.csv'):
                kept=[r for r in rows if batch(r['batch'])<=until]
            elif name=='baseline_scores.csv':
                kept=[r for r in rows if r['item_id'] in train_ids]
            else:
                kept=rows
            if len(kept)==len(rows):
                shutil.copyfile(data_dir/name,prepared/name)
            else:
                with (prepared/name).open('w',encoding='utf-8',newline='') as stream:
                    writer=csv.DictWriter(stream,fieldnames=list(rows[0]))
                    writer.writeheader();writer.writerows(kept)
    shutil.copyfile(test_path,prepared/'test.csv')
    folder=prediction_dir/'runs'/run_id
    folder.mkdir(parents=True)
    command=[python or default_python(),str(ROOT/'model_entry.py'),'--data-dir',str(prepared),
             '--out',str(folder/'prediction.csv'),'--details-out',str(folder/'details.json')]
    if progress:
        progress('predicting')
    log_path=work_dir/run_id/'model.log'
    # Model environment inherits no conversational API key; inference is fully offline.
    environment={k:v for k,v in os.environ.items() if not k.endswith('API_KEY')}
    environment['PYTHONIOENCODING']='utf-8'
    with log_path.open('w',encoding='utf-8') as log:
        result=subprocess.run(command,cwd=MODEL_ROOT,stdout=log,stderr=subprocess.STDOUT,env=environment,
                              creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if result.returncode:
        raise ValueError('主体预测运行失败，请查看 '+str(log_path))
    if progress:
        progress('validating')
    validate_bundle(folder,prepared)
    document=json.loads((folder/'details.json').read_text(encoding='utf-8'))
    document['source_sha256']={name:sha256(data_dir/name) for name in INPUT_FILES if (data_dir/name).exists()}
    document['source_sha256']['test.csv']=sha256(test_path)
    (folder/'details.json').write_text(json.dumps(document,ensure_ascii=False,allow_nan=False,indent=2),encoding='utf-8')
    document, predictions=validate_bundle(folder,data_dir)
    temp=prediction_dir/'active.tmp'
    temp.write_text(json.dumps({'bundle':folder.relative_to(prediction_dir).as_posix()},ensure_ascii=False),encoding='utf-8')
    os.replace(temp,prediction_dir/'active.json')
    return {'run_id':run_id,'row_count':len(predictions),'query_batches':document['query_batches'],
            'csv_sha256':document['csv_sha256'],'folder':str(folder)}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description='生成与选品助手匹配的主体模型预测')
    parser.add_argument('--data-dir',type=Path,required=True)
    parser.add_argument('--prediction-dir',type=Path,default=ROOT/'predictions')
    parser.add_argument('--work-dir',type=Path,default=ROOT/'artifacts'/'model_runs')
    parser.add_argument('--model-python',default=default_python())
    args=parser.parse_args()
    print(json.dumps(run_model(args.data_dir,args.prediction_dir,args.work_dir,args.model_python),ensure_ascii=False))
