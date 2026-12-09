# 主体模型与附加题接口

登录使用 HttpOnly、SameSite=Strict 的本机会话 cookie。除登录状态与登录接口外，所有 `/api/` 路径要求已登录；缺少登录返回 HTTP 401。POST 使用 `application/json`，网页调用须同源。错误结构为 `{"error":"具体原因"}`。

## HTTP 接口

| 方法与路径 | 输入 | 输出／用途 |
|---|---|---|
| GET /api/auth/status | 无 | authenticated、env_path（相对路径）、env_path_base（路径基准）；不返回密钥或绝对路径 |
| POST /api/auth/login | provider、api_key；other 另填 base_url、model | 验证模型连接，保存 env，设置 cookie |
| POST /api/auth/logout | `{}` | 删除密钥配置，失效 cookie |
| GET /api/model/status | 无 | ready、query_count、query_batches、training_batches、generated_at、job |
| POST /api/model/run | `{}` | HTTP 202，返回后台任务 id、state、phase；正在运行则返回同一任务 |
| GET /api/model/jobs/{id} | 任务 ID | 任务状态、阶段、完成结果或错误；未找到返回404 |
| GET /api/items?q=&mode=all&page=1 | 搜索、决定筛选、页码 | 每页30件；score、verdict、origin_kind |
| GET /api/items/{item_id}/analysis | 商品 ID | rare.analysis.v1，下方定义 |
| POST /api/sessions | item_id、market（GB/CN/US） | 会话、商品快照与 model_analysis |
| POST /api/sessions/{id}/chat | message，可选 market_request | 问答、相关证据、模型分析 |
| POST /api/sessions/{id}/override | decision、operator、reason_code、reason、evidence_ids、confirmed | 追加人工决定，不改主体输出 |
| GET /api/sessions/{id} | 会话 ID | 会话与最新对应商品结果 |
| GET /api/sessions/{id}/verify | 会话 ID | 本地证据链完整性检查 |
| GET /api/sessions/{id}/export | 会话 ID | 会话与证据 ZIP，不含 API Key |

模型任务阶段为 preparing、predicting、validating、completed 或 failed；state 为 running、completed 或 failed。模型计算与聊天分开，离线预测不使用登录 API Key。接口不接收远程用户传入的任意命令或数据路径；数据目录与主体解释器在服务启动时指定。

## rare.analysis.v1

以下仅为结构示例，数值不是具体商品的预测：

```json
{
  "schema_version": "rare.analysis.v1",
  "item_id": "example",
  "batch": "B06",
  "ranking": {"score": 0.62, "main_score": 0.60, "objective": "trial_priority"},
  "admission": {"decision": "放行", "margin": 0.0581818182, "main_margin": -0.02, "threshold": 0.0, "rule": "margin >= 0"},
  "routing": {
    "fallback_weight": 0.5,
    "coverage": {"leaf_new": true, "main_new": false, "uncovered": false, "leaf_missing": false, "main_missing": false},
    "fallback": {"probabilities": {"S": 0.1, "A": 0.2, "B": 0.2, "C": 0.4, "D": 0.1}, "mapped_score": 0.64, "expected_gain": 3.9, "pass_loss": 2.0, "reject_loss": 3.2, "margin": 0.1363636364}
  },
  "provenance": {"kind": "main_model", "label": "主体模型结果", "source": "主体模型 / prediction.csv", "feature_attribution_available": false, "training_batches": ["B01","B02","B03","B04","B05"], "query_batches": ["B06"], "generated_at": "ISO-8601", "csv_sha256": "sha256"}
}
```

字段值以实际运行结果为准。`ranking.score` 与 `admission.margin` 分别产生，不能互相代替。`routing.fallback` 在未触发回退时为 null；其中 mapped_score 是回退增益映射到主营类目组内分位数后的排序分。预期代价与五档概率仅描述该回退分支。`feature_attribution_available=false` 表示接口没有逐特征归因。

provenance.kind 区分 main_model（当前主体计算）、archived_prediction（归档预测）、baseline_reference（资料包参考）与 unavailable（未计算）。归档与基线缺少的 margin、threshold、routing 返回 null，不从排序分补造。

## rare.prediction.v1 文件接口

在附加题目录中使用诊断入口（由 model_bridge.py 自动调用）：

```text
python model_entry.py --data-dir DATA --out prediction.csv --details-out details.json
```

主体 predict.py 仍仅接收原有 --data-dir、--out 参数。附加题 model_entry.py 调用相邻主体的同一套计算函数，并由本目录 model_contract.py 导出诊断。CSV 固定为 `item_id,score,decision`。JSON 顶层包含 schema_version、producer=RARE、generated_at、training_batches、training_rows、query_batches、row_count、csv_sha256、input_sha256、code_sha256、adapter_sha256 和 items。每个 item 包含 item_id、batch、cold_start、ranking、admission、routing。JSON 不包含商品真实档位、原始属性或模型密钥。

适配器校验准备输入后额外记录 source_sha256，用来与网页当前原始资料目录匹配。input_sha256 指向按批次截取后的实际模型输入；code_sha256 记录参与本次运行的主体代码与配置，adapter_sha256 记录附加题诊断入口与导出器。只有完整通过校验的运行可写入 active.json。失败运行不替换现有生效结果。


## 决策原因 explanation

新的 `rare.prediction.v1` 商品记录及 `rare.analysis.v1` 响应增加 `explanation`；旧结果为 null，更新模型分析后生成。`method=decision_path_deltas`，包含 summary、negative_factors（最多3项）、positive_factors（最多2项）、decisive_step、steps、final_margin。

每步含 label、stage、before、after、delta、condition_fields、model_family。delta=after-before；第一步从0开始，相邻步骤衔接，全部 delta 相加等于 admission.margin。decisive_step 为最终驳回商品最后一次从非负边际转为负边际的环节。校验器拒绝不连续或与当前最终边际不符的解释。

标签依据实际模型 family、输入配置和适用条件产生，不从模型名称猜测特征贡献。文本分支使用联合标签，未拆分的初始预测保留“综合基础预测”。这些是顺序计算路径，不能作为独立特征贡献或修改商品后的因果预测。排序轨变化不作为放行原因。

`decision_trace.py` 在附加题进程中为主体函数的副本插入观察调用，不改写主体文件或计算语句；`adapter_sha256` 增加此文件的摘要。网页立即展示原因，聊天通过站内证据引用同一份计算结果。
