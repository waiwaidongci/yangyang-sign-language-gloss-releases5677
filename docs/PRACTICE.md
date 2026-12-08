# 练习安排（practice arrangement）

老师按已观察的手形、位置和动作次序提交练习请求，服务从**当前已发布片段**中为
每个动作步指定一个主片段，并给出整个安排的唯一主片段。东区班默认以
`east-campus`（东区变体）为准；其他变体（如 `west-campus`）的片段即使完整匹配，
也只是“换入片段”，不计入东区已核练习。

## 动作

| 动作 | 说明 |
| --- | --- |
| `arrange-practice` | 提交/重试练习安排（按 `plan` 幂等；同名别名见下） |
| `inspect-practice-plan` | 回查已存安排：对照当前证据重算并列出失效编号 |
| `list-practice-plans` | 按编号游标列出安排 |

兼容别名：`create-practice-arrangement`、`create-practice-plan`、
`arrange-practice-plan`、`plan-practice`、`schedule-practice`、
`submit-practice-arrangement`、`build-practice-arrangement`、
`assign-practice-clips`、`practice-arrange`、`practice-plan`、
`practice-schedule`、`practice-session`、`practice-arrangement`、`create-practice`
均指向 `arrange-practice`；`get-practice-plan`、`get-practice-arrangement`、
`get-practice`、`practice-plan-detail`、`replay-practice-arrangement`、
`recheck-practice-plan`、`lookup-practice-plan` 指向回查；
`list-practice-arrangements`、`practice-plans`、`practice-plan-history`
指向列表。

## 请求

```json
{
  "plan": "east-week-01",
  "campus": "east",
  "shape": "flat",
  "place": "neutral",
  "movement": ["outward", "twist", "hold"],
  "use": "course"
}
```

- `shape`、`place`、`movement` 必填，取值与词形检索一致
  （`shape` 见 `semantics.SHAPES`，`place` 见 `PLACES`，`movement` 为 1–12 个
  `up/down/inward/outward/arc/twist/contact/hold` 有序步）。
- 班级范围可用 `variant`（直接给变体编号，如 `east-campus`）或
  `campus`/`class`/`district`（`east`、`east-campus`、`东区`、`东校区` 等）。
  缺省按东区班处理，目标变体为 `east-campus`。
- `plan` 是安排编号（小写标识符）。省略时由规范化请求摘要生成稳定的 `auto-…`
  编号；同一请求重试不会新增记录。同一 `plan` 绑定不同请求返回 409
  `plan_reused`。

## 结果与判定

顶层关键字段：

- `status`（同义 `outcome`/`reason`）：
  - `verified`：东区变体存在完整覆盖动作次序的片段，主片段计为已核练习；
  - `missing_movement`：东区有同手形/位置的候选，但动作次序不完整；
  - `switch_variant`：东区没有可用的完整候选，而其他变体有完整片段；
  - `no_candidate`：当前片段中没有同手形/位置的候选。
- `verified` / `counts_as_verified_practice`：整个安排是否构成已核练习。
- `primary`（同义 `primary_clip`/`primary_segment`/`main_clip`）：**唯一**主片段，
  含 `id`（源记录编号）、`clip`、`variant`、`start_ms`、`end_ms` 及分析字段
  `missing_steps`、`movement_cost`、`scope_match`、`verified`。
- `missing_steps`：主片段缺失的请求动作步（按次序）；`diagnosis.message` 是
  写明缺哪步、换变体还是补动作的中文说明，`diagnosis.code` 与 `status` 相同，
  `diagnosis.remedy` 为 `use_local_complete_clip` / `record_missing_movement` /
  `switch_variant` / `source_clips`，`diagnosis.suggested_variant` 给出建议变体。
- `steps`（同义 `assignments`）：为每个请求动作步给出一个主片段
  `{index, movement, covered, primary, record_id}`；没有片段覆盖时
  `covered=false`、`primary=null`。
- `clips`（同义 `executable_clips`/`candidates`）：当前可见的全部同手形/位置
  可执行片段，每个都带时码与逐片段 `missing_steps`、`verified`。动作不完整的
  候选保留在其中，但 `verified=false`，不算已核练习。
- `withheld`：被临时撤下（`flag-evidence` 的 block 事件）且与本请求同形的片段。
- `version`、`incident_sequence`：计算所依据的发布版本与撤下事件水位。

选择次序（稳定排序）：本区变体优先 → 动作完整优先 → 缺失步数少 → 对齐代价小 →
变体/片段/时码/编号。因此东区存在不完整片段时，它仍是唯一主片段并报告缺步；
只有东区完全没有同形候选时，才把其他变体的完整片段作为唯一主片段，且明确标记
`scope_match=false`、`verified=false`（换变体建议）。

## 源数据更新与回查

源包撤下/更新并重新发布后，`arrange-practice` 重试同一 `plan`：

- 不新增安排记录（`created=false`，`practice_plan` 每行一个编号）；
- 顶层结果按当前发布重算：已从当前版本删除或被 block 的失效片段不再出现在
  `clips` 中，不算可练项；
- `origin` 保留首次安排的状态与原主片段编号；`original_record_ids` 给出首次
  候选编号。

`inspect-practice-plan` 返回：

- `origin`：首次落库的完整安排（含原编号与时码）；
- `current`：按当前证据重算的安排；
- `record_changes` / `invalidated_records`：每个原编号的
  `current` / `updated` / `withdrawn_from_release` / `temporarily_withheld` 状态；
- `original_primary_record`：从首次发布版本的不可变 `published_record` 中取回的
  原主片段证据，因此原编号始终可回查；也可用
  `browse-publication {"version": <origin_version>}` 核对旧发布。

## 命令行与 HTTP

```sh
python3 -m service --db state/demo.sqlite3 arrange-practice \
  --input examples/practice-arrange.json
python3 -m service --db state/demo.sqlite3 inspect-practice-plan \
  --json '{"plan":"east-week-01"}'
python3 -m service --db state/demo.sqlite3 demo --scenario fixtures/practice-demo.json
```

HTTP：`POST /v1/actions/arrange-practice`（请求体同上），
`POST /v1/actions/inspect-practice-plan`，`POST /v1/actions/list-practice-plans`。
`GET /v1/actions` 可发现全部动作。端到端示例见
[`examples/practice.http`](../examples/practice.http) 与
[`fixtures/practice-demo.json`](../fixtures/practice-demo.json)；可复用数据见
[`fixtures/practice-campus-clips.json`](../fixtures/practice-campus-clips.json)。
