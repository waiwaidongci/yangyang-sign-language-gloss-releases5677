# 手语学习词形变体短片片段的操作演示

在工程根目录对新库运行 `python3 -m service --db state/demo.sqlite3 demo`。输出逐步列出结构化响应。使用 `python3 -m service actions` 获取其余操作，`locate-gloss-segment` 是一个可单独调用的业务入口。按下表准备前置状态后，再执行该动作。

| 步骤 | 动作 | 核对字段或状态 |
| --- | --- | --- |
| 1 | `stage-gloss-clips` | `packet`、`accepted`、`rejected` |
| 2 | `show-source-rejections` | `next_position`、`rejected` |
| 3 | `publish-gloss-index` | `version` |
| 4 | `locate-gloss-segment` | `outcome`、`match_ids` |
| 5 | `capture-learning-query` | `case`、`created` |
| 6 | `flag-evidence` | `incident_sequence` |
| 7 | `locate-gloss-segment` | `outcome` |
| 8 | `replay-observation` | `result_changed`、`live_outcome` |
| 9 | `review-observation` | HTTP 409 |
| 10 | `clear-evidence` | `incident_sequence` |
| 11 | `stage-gloss-clips` | `packet`、`accepted`、`rejected` |
| 12 | `publish-gloss-index` | `version` |
| 13 | `locate-gloss-segment` | `outcome`、`match_ids` |
| 14 | `restore-gloss-index` | `version`、`restored_from` |
| 15 | `locate-gloss-segment` | `outcome`、`match_ids` |
| 16 | `review-observation` | `verdict`、`ordinal` |
