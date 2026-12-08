# 早知道 · 选品助手（附加题）

用于解释商品为什么放行或驳回的本地 Web 助手。它读取 RARE 主体模型的实际结果，结合商品、店铺和类目资料回答追问，并可检索公开市场信息。

**本仓库只包含附加题。整个附加题文件夹必须放在主体代码解压目录下，与主体的 `predict.py` 所在目录构成父子关系。主体代码及权重通过压缩包单独提交，不在本仓库发布。**

## 1. 放置位置

先解压主体代码压缩包，找到包含 `predict.py`、`legacy_predict.py`、`novel.py`、`recipe.json` 和 `weights/` 的目录。将本仓库放进这个目录，建议命名为 `additional question`：

```text
工作目录/
├─ O1_爆品早知道_资料包/             # 自行提供的赛方数据
├─ DS.env                          # 登录后保存的 API 配置
└─ submit/                         # 主体压缩包解压后的代码根目录
   ├─ predict.py                   # 主体独立预测入口
   ├─ legacy_predict.py
   ├─ novel.py
   ├─ features.py
   ├─ recipe.json
   ├─ fallback_config.json
   ├─ weights/
   ├─ ...                         # 主体压缩包内的其他文件
   └─ additional question/        # 本仓库的完整内容
      ├─ README.md
      ├─ server.py
      ├─ model_bridge.py
      ├─ model_entry.py
      ├─ decision_trace.py
      ├─ model_contract.py
      ├─ static/
      ├─ predictions/
      └─ docs/
```

在主体解压目录执行：

```powershell
git clone https://github.com/qiong-wan/SHEIN-O1-additional-question.git "additional question"
cd "additional question"
```

也可以下载仓库 ZIP，解压后将文件夹放到上述位置。`server.py` 应位于 `主体目录/additional question/server.py`，避免多套一层仓库文件夹。文件夹名称可以不同，但父目录必须是主体代码根目录。

主体压缩包、模型权重和官方资料包不随本仓库下载。主体单独运行不依赖附加题，也不需要 API Key。

## 2. 环境与启动

网页服务使用 Python 3.10+，安装本目录依赖：

```powershell
python -m pip install -r requirements.txt
```

主体模型使用主体 README 所列环境和依赖：numpy 1.26.4、pandas 2.2.3、scipy 1.13.1、scikit-learn 1.5.2、lightgbm 4.5.0、xgboost 2.1.4。网页和主体可以使用不同的 Python 环境；`--model-python` 指定已安装主体依赖的解释器。

以下为本机目录示例，在 `additional question` 目录执行：

```powershell
python server.py --data-dir "D:\SHEIN AI\O1_爆品早知道_资料包" --model-python "C:\Users\lenovo\anaconda3\envs\SHEIN\python.exe" --env-file "D:\SHEIN AI\DS.env"
```

将路径替换为自己的实际位置。打开 **http://127.0.0.1:8765/**。服务仅监听本机；停止服务按 `Ctrl+C`。

也可以使用 PowerShell 启动脚本：

```powershell
.\start.ps1 -DataDir "D:\SHEIN AI\O1_爆品早知道_资料包" -ModelPython "C:\Users\lenovo\anaconda3\envs\SHEIN\python.exe"
```

| 参数 | 环境变量 | 默认值／作用 |
|---|---|---|
| `--data-dir` | `DATA_DIR` | 主体目录上一级的 `O1_爆品早知道_资料包` |
| `--model-python` | `MODEL_PYTHON` | 优先使用配置；否则尝试网页 Python 下的 `envs/SHEIN/python.exe`，不存在时使用网页 Python |
| `--prediction-dir` | `PREDICTION_DIR` | 本目录 `predictions/`，保存生效结果与运行批次 |
| `--env-file` | `DS_ENV_FILE` | 主体目录上一级的 `DS.env` |
| `--port` | — | `8765` |

## 3. 登录和使用

1. 登录页选择 **DeepSeek（推荐）**，输入 API Key，默认模型为 `deepseek-flash`。选择“其他”时填写 API 基础地址、模型名和密钥；服务商须兼容 Chat Completions 及 JSON 对象输出。
2. 左侧“全部商品”支持搜索、决定筛选和分页，目录栏可以收起。选择商品后，查看其模型结果、店铺快照和类目趋势。
3. 首次使用，在“决定”标签点击 **更新模型分析**，后台调用主体模型。完成后自动刷新结果。运行耗时取决于权重命中情况；未命中时主体按原训练程序重新拟合。
4. “决定”标签直接显示“为什么不放行／为什么放行”、主要下拉与上拉环节，以及完整边际变化。当前查询批次的旧主体结果没有解释数据时，点击“更新模型分析”生成；历史归档商品继续展示原有参考，不补造决策路径。
5. 在对话框追问，例如“为什么驳回？”“店铺评分与当前结论有什么关系？”“还有哪些依据？”助手保留同一商品会话中的上下文。
6. 在“市场”标签查询搜索热度、社媒风格或零售观察，并在“依据”中查看来源、读取时间与摘要。站外信息用于分析市场背景；它不会直接改写主体排序分和决定。DeepSeek 联网工具需要对应服务可用；其他模型服务商不自动获得 DeepSeek 搜索能力。
7. 使用结束点击 **退出登录**，清除 env 与内存中的 API 配置，并使旧登录失效。

密钥验证通过后以明文写入指定 env 文件。仅关闭网页不会清理密钥；使用后应退出登录，或在 env 中手动删除 API 配置并重启后端。API Key、会话记录和联网快照不进入 GitHub 仓库。

## 4. 主体与附加题如何连接

```text
网页 / model_bridge.py
    → 本目录 model_entry.py（在主体 Python 环境运行）
    → 上一级主体的 fallback → compose → merge
    → prediction.csv + 本目录 model_contract.py 导出的 details.json
    → 校验通过后更新 active.json
    → 页面与选品助手读取
```

- `model_bridge.py`：准备本次数据、检查训练与查询批次、运行主体函数入口、校验结果并切换生效指针。
- `model_entry.py`：调用相邻主体的同一套计算和输出校验函数，保留排序与边际的中间值。附加题不复制训练算法或权重。
- `decision_trace.py`：在附加题的独立模型进程内观察主体函数完成的边际赋值，记录每步前后数值；主体源码、配置和权重不被改写，函数中的原计算语句照常执行。运行结束恢复进程内函数引用。
- `model_contract.py`：将实际计算出的排序分、主模型与最终边际、回退条件、权重及分支代价写成诊断 JSON，同时记录数据、主体代码和适配器摘要。
- `decision_reading.py`：将实际路径整理成对话解读，计算关键下拉后的恢复需求、后续净变化及剩余差距。
- `server.py`：提供登录、商品目录、分析接口、对话和证据记录。已有真实路径时使用专门的解释提示词，说明环节含义及正负信号如何影响决定；追问保留上下文，不强制追加趋势工具。普通原因问答仅传入相关路径证据，避免把评分或商家等级误当成单独加分项。

主体 `predict.py` 保持原有 `--data-dir`、`--out` 接口，输出 `item_id,score,decision` 三列 CSV。`--details-out` 只属于附加题的 `model_entry.py`，不要求修改主体代码。

也可在登录网页前生成结果：

```powershell
python model_bridge.py --data-dir "D:\SHEIN AI\O1_爆品早知道_资料包" --model-python "C:\Users\lenovo\anaconda3\envs\SHEIN\python.exe"
```

`model_bridge.py` 会将资料包中的 `test_public.csv` 转为本次准备目录内的 `test.csv`；两者同时存在时优先读取 `test.csv`。原数据目录保持只读。

页面分别展示：

- **试销排序分**：同批次商品的试销优先级。
- **商品结论**：最终放行边际大于或等于 0 时放行，否则驳回。
- **决策原因**：直接展示实际决策路径中下拉／上拉幅度最大的环节，以及最后使边际从非负变为负数的环节。各步增量从零起相加，严格等于最终放行边际。
- **决策路径**：主模型边际、实际回退条件与权重、最终融合边际。

解释属于按执行顺序记录的决策变化，不是独立特征 SHAP。“属性文本与结构联合预测”表示该分支共同读取文本和结构数据，不能据此推断文案差或某个属性词有问题；“类目适用的综合预测”表示该分支在该类目启用。后续分支可以覆盖或抵消前面的变化，完整路径会保留这些步骤。助手引用本次真实路径，不借用资料包 top3 填补解释。
- **历史参考**：资料包基线及开发归档，与当前主体结果分开标记。基线 top3 不作为当前主体的逐特征归因。

## 5. 资料包数据的用途

启动网页需要以下文件。商品主表可名为 `test.csv` 或 `test_public.csv`，其余文件使用表中名称；保持赛方原有表头和字段格式。

| 文件／字段 | 主体模型 | 附加题 |
|---|---|---|
| `train.csv` | B01—B05 商品特征与真实 S/A/B/C/D 标签用于训练 | 展示历史商品；对话输入移除真实标签 |
| `test.csv` / `test_public.csv` | 当前待预测商品，不能含 `tier` 列 | 查询商品、展示本次结果 |
| 主表 `attr_vals` | 属性文本特征 | 本地商品展示及解释；站外查询不发送原始属性组合 |
| `shop.csv` | 店铺注册批次等结构特征 | 作为主体输入侧表；网页主要展示主表与历史快照 |
| `shop_hist_monthly.csv` | 按店铺与商品上架批次精确匹配历史快照 | 展示对应累计商品数和历史命中率等信息 |
| `category_trend.csv` | 同批次滞后需求、类目供给占比 | 展示截至商品上架批次的类目趋势 |
| `cost_matrix.csv` | 官方放行／驳回代价口径，模型各分支按主体既有逻辑使用 | 解释错放、错拒代价 |
| `baseline_scores.csv` | 不作为当前主体预测的特征输入 | 历史参考分与 top3；仅加载训练商品对应行 |
| `audit_reason_dict.csv` | 不作为主体训练输入 | 12 类审核理由及条件核对 |
| `human_review_sample.csv` | 不作为主体训练输入 | 历史审核复盘，保留来源；不直接覆盖当前决定 |

与 RARE 报告一致的边界：训练标签早于目标批次，使用上架时可见商品信息，店铺与类目快照按商品批次匹配，排序和放行分别计算。适配器将侧表截至本次查询的最大批次；主体再逐商品匹配快照。快照缺失时保留缺失，不用较晚批次补齐。

报告说明题包练习分数使用过 B05 标签拟合，助手将其标为历史参考，不视作主体的跨批验证成绩。助手的历史趋势展示与公开市场检索是附加解释功能，不进入离线主体训练。

## 6. 接入 B07 或更换数据目录

程序支持读取后续查询批次。正式 B07 使用赛方提供的 B07 商品及配套侧表，训练集仍为 B01—B05；报告规定 **B07 店铺业绩只结算到 B05**。不要将 B06 预测当作标签加入训练，也不要自行补入尚未结算的业绩。

1. 新建数据目录，将 B07 无标签商品命名为 `test.csv`，放入上表的其他资料文件。新增店铺及类目需有对应侧表记录，字段结构保持一致。
2. 为新数据使用单独的预测目录，先生成 B07 结果：

```powershell
python model_bridge.py --data-dir "D:\SHEIN AI\data-B07" --prediction-dir "D:\SHEIN AI\submit\additional question\predictions-B07" --model-python "C:\Users\lenovo\anaconda3\envs\SHEIN\python.exe"
```

3. 停止旧网页服务，再使用相同数据目录、相同预测目录启动：

```powershell
python server.py --data-dir "D:\SHEIN AI\data-B07" --prediction-dir "D:\SHEIN AI\submit\additional question\predictions-B07" --model-python "C:\Users\lenovo\anaconda3\envs\SHEIN\python.exe"
```

校验器要求训练批次早于查询批次，预测覆盖全部查询商品，CSV 与诊断一致，决定与边际符号一致。生效结果绑定输入文件摘要：若更换数据却继续加载原 B06 指针，服务会报“主体预测与当前数据不匹配”。按上述独立目录流程重新生成即可。网页目前通过启动参数读取数据，没有上传 CSV 的界面。

已完成真实 B06 的 3,000 件端到端运行。B07 的适配入口使用合成数据验证；真实 B07 商品尚未进行本机完整预测。报告中的模拟 B07 验收属于主体报告记录。

## 7. 运行文件、历史结果与交付

- `artifacts/model_runs/<run_id>/`：准备输入和主体运行日志。
- `predictions/runs/<run_id>/`：同次运行的 `prediction.csv` 与 `details.json`。
- `predictions/active.json`：当前生效结果指针，校验完成后原子替换；失败运行不替换已有结果。
- `artifacts/`：本地会话、证据快照及记录。结果变化后保留旧审计记录，当前对话开启新的分析段落。
- `predictions/v22_*.csv`：开发阶段归档，仅在原资料包摘要匹配时加载；当前主体结果优先。界面统一使用“模型分析”等业务名称。

运行生成的结果、active 指针、日志、会话、密钥与缓存均被 `.gitignore` 排除。GitHub 中保留代码、文档、静态资源和已有开发归档，首次克隆后需自行运行主体得到当前完整诊断。

主体提交：在赛方“隐藏榜代码包”入口上传主体压缩包；公开预测 CSV 按赛方字段要求单独提交。附加题通过本 GitHub 仓库交付，并在补充说明中提供仓库链接。主体压缩包可独立运行，不包含本仓库的运行记录和凭证。

## 8. 验证与接口文档

网页环境中运行（需要本地资料包；可用 `DATA_DIR` 指定）：

```powershell
python -m unittest test_model_bridge test_auth test_explanation -q
```

主体环境中验证附加题入口与主体入口的 CSV 一致性，使用合成输出，不重新训练：

```powershell
& "C:\Users\lenovo\anaconda3\envs\SHEIN\python.exe" -m unittest test_decision_trace test_model_entry -q
```

真实输出可用赛方 `validate_submission.py --pred 预测CSV --items 查询商品CSV` 检查格式。登录测试使用临时凭证，不改真实 env。

本机完整 B06 运行结果为放行 1,753 件、驳回 1,247 件，与报告计数及已有提交对照存在差异；具体记录见 [主体接口适配](docs/主体接口适配.md)。本次拆分验证仅检查入口计算和导出一致性，不以合成测试替代完整模型成绩。

- [HTTP 与文件接口](docs/API.md)
- [报告口径与本机运行记录](docs/主体接口适配.md)
- [预测归档说明](predictions/README.md)
- `docs/01_` 至 `docs/10_` 为开发过程记录，当前安装方式以本 README 为准。
