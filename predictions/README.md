# 预测结果目录

- `active.json` 指向当前经过校验的主体结果，在本机运行后生成，不随 GitHub 发布。
- `runs/<run_id>/prediction.csv` 保留官方三列输出，`details.json` 记录同次计算的边际和回退信息；二者在本机生成，不随 GitHub 发布。
- `archive_data.json` 限定旧预测适用的原始资料包摘要；`v22_*.csv` 和 `manifest.json` 是迁移前保留的历史归档。

当前主体结果优先于归档结果。归档未提供的放行边际、回退权重不补造。完整接口见 `../docs/API.md`。

## 历史归档来源


B03/B04/B05 分别来自 `code/主体/Ver.22/artifacts/check1/<批次>/prediction.csv`，B06 来自 `code/主体/Ver.22/artifacts/submission_public.csv`。文件逐字节复制，仅用于附加题开发展示。

`manifest.json` 记录来源、目标文件与 SHA256。载入时按商品 ID 和对应上架批次匹配。没有使用 gap 验证、模拟 B07、旧基线预测冒充 V22，也没有使用商品真值。

共覆盖 13,966 件；B01/B02 的 9,034 件继续使用资料包基线。V22 排序分与资料包基线分分别保留来源名称，不统一解释为爆品概率。资料包 top3 归因仍属于原基线。
