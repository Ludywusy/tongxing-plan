# 《同行计划》FastAPI 接口契约 v0.1

本契约供 Flutter Android、FastAPI 服务和 B 的 Python 规划器及检测器对接。第二周提供建房、加入、个人偏好和房间快照。第三周新增候选发布、投票、选定、同版本确认和返回收集。服务启动和 SQLite 配置见[后端运行说明](week2-backend-run.md)。

第 4 节保留共享样例 1.1 的历史检测结果。Android 已归档 1.1 固定回归和 1.2 离线扩展，版本与哈希见[构建记录](week2-android-evidence.md)。第 2 节的第三周示例使用同一组房间、成员和候选 ID，供实现和测试核对。

## 1. 通用约定

- 基址为 `/api/v0.1`，请求和响应均用 JSON。下面的时间、金额、成员、候选和节点对应[共享演示样例](../fixtures/demo-trip.json)。示例房间为 `r-demo`，样例邀请码和成员凭证只用于说明格式。
- 建房发放发起人身份 `m01`；同一邀请码给另外三台手机各分配一个独立身份 `m02`–`m04`。服务端以 `Authorization: Bearer <member_token>` 识别房间成员。邀请码只用于加入，显示名只用于展示，请求体不得传入 `member_id`、`actor_id` 或角色来指定操作者。客户端应保存本机凭证，禁止在界面或日志展示。
- `organizer` 也是组内成员，同样要提交个人偏好、投票和确认所选版本。每个成员可改自己的偏好、读取房间快照、投自己的票及确认当前版本。仅发起人可发布候选、选或改选、返回补填、开始行程及处理行程变更。服务端检查所有权限和阶段。
- 成员、候选、节点 ID 均按字符串处理，稳定且不复用；成员 ID 在房间内唯一。金额均为人民币整数分，例如 `6400` 为 64 元。时间用带偏移的 ISO 8601，例如 `2026-11-21T13:30:00+08:00`，房间时区为 `Asia/Shanghai`。时间窗的开始必须早于结束。
- HTTP 成功返回下列业务对象；所有失败使用第 5 节的 `error` 结构。快照通过 GET 读取。App 在成功写入后以及重进房间时刷新；四机验收可手动刷新，不依赖实时推送。

## 2. 房间操作

| 操作 | 方法与路径（省略基址） | 谁可以操作 | 接入状态 |
| --- | --- | --- | --- |
| 建房 | `POST /rooms` | 新发起人 | 已实现 |
| 加入 | `POST /rooms/join` | 持有效邀请码的设备 | 已实现 |
| 保存个人偏好 | `PUT /rooms/{room_id}/preferences/me` | 房间成员本人 | 已实现 |
| 读取房间快照 | `GET /rooms/{room_id}` | 房间成员 | 已实现 |
| 发布候选 | `POST /rooms/{room_id}/candidates/publish` | 发起人 | 已实现，使用模拟路线 |
| 投票或改投 | `PUT /rooms/{room_id}/votes/me` | 房间成员本人 | 已实现 |
| 选择候选 | `POST /rooms/{room_id}/selection` | 发起人 | 已实现 |
| 确认同一版本 | `POST /rooms/{room_id}/confirmations` | 房间成员本人 | 已实现 |
| 返回收集 | `POST /rooms/{room_id}/reopen` | 发起人 | 已实现 |
| 自然语言抽取偏好草稿 | `POST /rooms/{room_id}/preferences/me/extract` | 收集阶段的房间成员本人 | 已实现，待跨端联调 |
| 查询分段路线 | `POST /rooms/{room_id}/routes/lookup` | 房间成员 | 已实现 |
| 开始行程 | `POST /rooms/{room_id}/start` | 发起人 | 已实现 |
| 预览或确认导出 | `POST /rooms/{room_id}/exports/preview`、`/exports/confirm` | 房间成员本人 | 已实现，设备写入待真机核对 |
| 预览行程变更 | `POST /rooms/{room_id}/changes/preview` | 发起人 | 已实现，模拟事件 |
| 取消或批准变更 | `POST /rooms/{room_id}/changes/cancel`、`/changes/apply` | 发起人 | 已实现，四机待联调 |

### 2.1 建房

`POST /rooms` 无需成员凭证。建房后进入 `collecting`，四人容量固定，发起人占一个名额。建房和加入均带 `Idempotency-Key`，长度为 1–128 字符。每台设备为每次新操作生成独立随机键（如 UUIDv4），响应未收到时带原键和原请求重试。成功结果和对应凭证保存在 SQLite，服务重启后可重放。相同操作的原键配不同请求返回 `409 IDEMPOTENCY_CONFLICT`。比较以解析后的字段为准，JSON 字段顺序不影响重试。

请求：

```json
{
  "room_name": "周六兰州半日游",
  "display_name": "甲",
  "trip_date": "2026-11-21",
  "timezone": "Asia/Shanghai"
}
```

`201 Created`：

```json
{
  "room_id": "r-demo",
  "invite_code": "DEMO42",
  "phase": "collecting",
  "capacity": 4,
  "member": { "member_id": "m01", "display_name": "甲", "role": "organizer" },
  "member_token": "example-token-m01"
}
```

### 2.2 加入

`POST /rooms/join` 无需成员凭证。邀请码不区分字母大小写。仅在收集阶段且有剩余名额时允许新的加入请求，已成功的重试仍返回原成员与凭证。加入后用返回的房间 ID 和本机成员凭证读取快照。

请求：

```json
{ "invite_code": "DEMO42", "display_name": "乙" }
```

`201 Created`：

```json
{
  "room_id": "r-demo",
  "phase": "collecting",
  "member": { "member_id": "m02", "display_name": "乙", "role": "member" },
  "member_token": "example-token-m02"
}
```

### 2.3 保存个人偏好

`PUT /rooms/r-demo/preferences/me`。只在 `collecting` 允许提交，按房间和凭证对应身份保存整份表单。同一成员再次保存覆盖旧值，不增加已提交人数；请求成功即标记该成员已提交。校验失败保留上一次有效提交。以下为甲的完整样例。

请求：

```json
{
  "available_windows": [
    { "start": "2026-11-21T13:00:00+08:00", "end": "2026-11-21T17:30:00+08:00" }
  ],
  "budget_cap": 8000,
  "budget_basis": { "includes_transport": true, "scope": "per_person", "share_rule": null },
  "allowed_transport": ["metro", "walk"],
  "taboo_tags": [],
  "must_visit_tags": [],
  "interest_tags": ["photo"],
  "interest_weight": { "photo": 3 },
  "walk_tolerance": 3000,
  "declared_level": {
    "must_return_by": "must",
    "budget_cap": "must",
    "transport": "prefer",
    "must_visit": "none",
    "walk": "prefer"
  }
}
```

`200 OK`：

```json
{
  "room_id": "r-demo",
  "member_id": "m01",
  "submission_status": "submitted",
  "submission_progress": { "submitted_count": 1, "required_count": 4 }
}
```

`available_windows` 和 `allowed_transport` 至少各有一项；`taboo_tags: []` 明确表示无禁忌。字段缺失、空答或口径未定时返回 `422 INVALID_INPUT`，由 App 指向需要补填的字段。联调版仅接收含往返交通的个人预算，以便与候选的逐人总费用直接比较；按组或不含往返交通的预算待拆分和换算口径对齐后接入。`must_visit_tags`、`interest_tags`、`interest_weight`、`walk_tolerance`（米）和 `declared_level` 为可选字段，按原值存储，首版硬约束检测暂不使用它们。

表单和服务按以下口径校验输入。

| 输入 | 处理口径 |
| --- | --- |
| `available_windows` | 至少 1 段，开始早于结束，所有时刻带偏移。传 `[]`、缺偏移或颠倒时段，返回 422，不用系统时间猜测。 |
| 时间比较与显示 | 内部按同一绝对时刻比较；页面统一换算为房间的 `Asia/Shanghai` 时间。`2026-11-21T13:00:00+08:00` 必须显示为 11 月 21 日 13:00，等价的 `05:00Z` 也显示为 13:00。不要将解析后的 UTC 小时直接显示，也不要依赖手机恰好使用房间时区。 |
| `budget_cap`、`cost_per_member` | 非负整数分，拒绝布尔值、小数及含糊的金额文本。等于个人上限通过；8100 分对上限 8000 分应解释超 100 分，即 1 元。 |
| `budget_basis` | 首版必须为 `includes_transport: true`、`scope: "per_person"`。缺口径、按组或不含往返交通均返回 422，引导成员明确或换算后自行提交，系统不自动分摊。 |
| 交通与禁忌 | 交通至少选 1 项；“都行”须由成员确认接受的具体方式，不能导出为 `[]` 或虚构的 `none`。禁忌明确为无时传 `[]`，缺填不能等同于无禁忌。 |
| 硬软属性 | 第一周的时间、预算、交通及明确禁忌按基线硬约束检查，`declared_level: prefer` 不会将它们降级。兴趣、步行容忍度和必去项的后续规则另行接入。 |

B 的直接调用接口目前只校验预算口径字段是否完整，尚未换算按组或不含往返交通的预算；HTTP 服务须先执行上述限制再调用检测器。App 0.2.0 已统一上海时区换算，自动化与真机复验范围见[Android 交付](week2-android.md)。

第三周服务在成功响应中追加 `preference_revision`。新房间从 `0` 开始，每次首次提交或已存表单内容实际改变时加 `1`。相同内容以校验、归一化后的表单比较，忽略 JSON 对象键顺序。相同表单重试和校验失败保持原值。第二周已有房间升级时保留身份和表单，为当前输入建立初始修订 `0`，后续保存按同一规则递增。

交通统一按 [机器码表](../schemas/transport-codes.json) 传输：`metro / bus / taxi / walk / bicycle`；仅将旧值 `bike` 映射为 `bicycle` 并去重，区分大小写。HTTP 输入的未知码、`none`、`other`、空列表返回 422。快照汇总还会兼容历史已存表单中的 `bike`；检测器在比较时归一，保留原始输入和指纹。离线原型的自定义交通继续使用独立的扩展样例，不自动转成联机交通码。

### 2.4 读取房间快照

`GET /rooms/r-demo`，无请求体。下面是四人均已提交、尚未发布候选时返回的 `200 OK`。所有成员读取相同的房间进度和汇总；`viewer_member_id` 随凭证变化。未满 4/4 时 `summary` 为 `null`。`common_windows: []` 或 `common_allowed_transport: []` 表示全员已填、但对应条件无共同取值。

```json
{
  "room_id": "r-demo",
  "room_name": "周六兰州半日游",
  "trip_date": "2026-11-21",
  "timezone": "Asia/Shanghai",
  "phase": "collecting",
  "capacity": 4,
  "organizer_member_id": "m01",
  "viewer_member_id": "m01",
  "members": [
    { "member_id": "m01", "display_name": "甲", "role": "organizer", "submission_status": "submitted" },
    { "member_id": "m02", "display_name": "乙", "role": "member", "submission_status": "submitted" },
    { "member_id": "m03", "display_name": "丙", "role": "member", "submission_status": "submitted" },
    { "member_id": "m04", "display_name": "丁", "role": "member", "submission_status": "submitted" }
  ],
  "submission_progress": { "submitted_count": 4, "required_count": 4 },
  "summary": {
    "common_windows": [
      { "start": "2026-11-21T13:30:00+08:00", "end": "2026-11-21T17:00:00+08:00" }
    ],
    "common_allowed_transport": ["metro", "walk"],
    "min_budget_cap": 8000
  },
  "candidates": [],
  "selected_plan": null,
  "locked_plan": null,
  "active_plan": null,
  "confirmation_progress": null,
  "pending_change": null
}
```

- `members` 只含已入房成员，`submission_status` 为 `pending` 或 `submitted`；快照不含任何成员凭证或他人完整表单。
- `summary.min_budget_cap` 为四人含往返交通的个人预算上限中的最小值，单位为分；它供比较行程参考。候选可行性仍按每位成员的实际承担额与其本人上限验证。
- 示例是第二周快照，第三周追加下表字段。旧客户端仍可读取同名字段。第三周客户端访问第二周服务时，缺失 `preference_revision` 表示该服务只支持收集流程，页面保留原有房间功能。
- `candidates` 是已发布候选数组。每项沿用样例的 `candidate_id`、`display_name`、`window`、`cost_per_member`、`nodes`，另带完整 `rule_result`。未发布时为空数组，发布后包含通过、不通过和缺项结果。算法结果见第 4 节。
- `selected_plan`、`locked_plan` 为 `{ "candidate_id": "c02", "version": "v1" }` 或 `null`。尚未开始行程时 `active_plan` 为 `null`；开始后带同样的 `candidate_id`、`version` 以及实际执行的 `window`、`cost_per_member`、`nodes`。待变更时它仍返回原行程，`pending_change` 另带可提交的预览。
- `confirmation_progress` 未选中时为 `null`，选中后包括 `mode`、`confirmed_member_ids`、`required_count`（格式见下）。变更应用后用 `mode: "organizer_change"`、`confirmed_member_ids: []`、`required_count: 0`；App 显示“发起人已确认变更”，继续保留原版本的成员确认记录。

第三周 `GET` 以及发布、投票、返回收集的成功响应使用同一快照结构。选定和确认沿用本节后面的成功响应，App 写入成功后再读 `GET`。

| 新增字段 | 类型与语义 |
| --- | --- |
| `preference_revision` | 非负整数。标识当前四份偏好的组合，保存语义见第 2.3 节。 |
| `collection_round` | 正整数。新房间和升级房间从 `1` 开始，每次成功返回收集时加 `1`。跨重启保留。 |
| `candidate_batch` | 对象或 `null`。有批次时返回 `candidate_batch_id`、`preference_revision`、`input_hash`、`dataset_version`、`planner_version`、`feasible_count` 和 `summary_message`。`summary_message` 为字符串或 `null`，可行数少于 3 时给出实际数量和原因。 |
| `voting` | 对象或 `null`。有批次时返回 `status`、`voted_count`、`required_count`、`counts`、`my_candidate_id` 和 `recommended_candidate_id`。`status` 为 `open`、`frozen` 或 `unavailable`，分别表示可投、选定后冻结、没有可行候选。 |

`candidate_batch_id` 是房间内唯一且永不复用的字符串。`input_hash` 由服务端记录，标识本次规划的完整输入。`dataset_version` 和 `planner_version` 分别指明使用的数据与算法版本。`rule_result.input_fingerprint` 仍由 B 为原检测输入生成。`selected_plan.version` 标识实际选择与成员确认，跨改选、返回收集和重启单调递增。

`voting.required_count` 等于 `4`。`counts` 是候选 ID 到整数票数的对象，包含当前批次所有可投候选，零票也返回。`voted_count` 等于 `counts` 之和。`my_candidate_id` 随凭证变化，未投为 `null`。其他成员的个人选票留在服务端。`recommended_candidate_id` 在投满 4/4 前为 `null`。同一房间的票数、推荐及实际选定对所有成员一致。

### 2.5 选择候选

`POST /rooms/r-demo/selection`。发起人在当前批次投满 4/4 后，于 `candidates` 或 `confirming` 阶段选择任一 `feasible` 候选。`expected_plan_version` 必填，首选传 `null`，改选传快照中当前选定版本。首选产生 `v1`，冻结投票并进入 `confirming`。改选分配下一版本、清空当前确认和锁定，历史仍归原版本。同一批次重复选择当前候选返回 `200` 及当前进度。请求改到另一候选时，预期版本必须匹配当前选定版本，否则返回 `409 STALE_PLAN_VERSION`。

请求：

```json
{ "candidate_batch_id": "b01", "candidate_id": "c02", "expected_plan_version": null }
```

`200 OK`：

```json
{
  "room_id": "r-demo",
  "phase": "confirming",
  "selected_plan": { "candidate_id": "c02", "version": "v1" },
  "locked_plan": null,
  "confirmation_progress": {
    "mode": "member_confirmation",
    "confirmed_member_ids": [],
    "required_count": 4
  }
}
```

### 2.6 确认同一版本

`POST /rooms/r-demo/confirmations`。每位成员用自己的凭证提交快照里的 `candidate_id` 和 `version`。同一成员重复确认当前版本返回 `200`、`accepted_new: false`，人数和事件保持原值。改选后提交旧版本，或返回收集后再提交旧确认，均返回 `409 STALE_PLAN_VERSION`。最后一人确认后锁定，阶段仍为 `confirming`，等发起人开始行程。

请求（丁提交）：

```json
{ "candidate_id": "c02", "version": "v1" }
```

`200 OK`（第 4 人确认后）：

```json
{
  "room_id": "r-demo",
  "phase": "confirming",
  "selected_plan": { "candidate_id": "c02", "version": "v1" },
  "locked_plan": { "candidate_id": "c02", "version": "v1" },
  "confirmation_progress": {
    "mode": "member_confirmation",
    "confirmed_member_ids": ["m01", "m02", "m03", "m04"],
    "required_count": 4
  },
  "accepted_new": true
}
```

### 2.7 发布候选

`POST /rooms/r-demo/candidates/publish`。仅发起人可在 `collecting` 阶段、已入房和已提交均为 4/4 时发布。本操作提交从快照读取的收集轮次和偏好修订号。

```json
{ "collection_round": 1, "preference_revision": 4 }
```

服务读取四份最新的完整个人偏好，按每位成员的实际费用和约束调用 B 的规划与检测。规划输入包含房间日期和时区、四份按成员 ID 标识的归一化表单及数据和规划版本，房间汇总字段供页面展示。计算结束后，服务在写入事务中核对收集轮次、阶段、偏好修订和输入所用数据及算法版本，输入失效时返回 `409 STALE_PLANNING_INPUT`。当前仍有同轮次、同修订的活动批次时，并发发布或重试返回该批次的当前快照。

成功返回 `200 OK` 和更新后的快照，进入 `candidates`。批次内容固定，已发布的候选和评分可在 `candidates`、`confirming` 期间持续读取。可行组合不足时保留实际数量、可取得的规则结果和 `summary_message`。零可行候选时 `voting.status` 为 `unavailable`、`counts` 为 `{}`，发起人可返回收集；规划器暂时失败时返回 `503 PLANNING_UNAVAILABLE`，保留当前收集状态。服务端用四份最新偏好和 D 数据包生成候选，按规划分数发布最多 3 个可行候选。可行候选不足时，补充有可用规则结果的候选供成员查看。候选注明来源和模拟属性。

每项候选保留 `candidate_id`、`display_name`、`window`、`cost_per_member`、`nodes` 和第 4 节的 `rule_result`。`window` 使用已有 `{start, end}` 格式，`nodes` 沿用样例节点结构。第三周补充以下字段。缺成本时在 `incomplete` 候选上将缺失成员的费用设为 `null`，缺时间窗时 `window` 为 `null`，保留检测缺项供客户端指引。

| 字段 | 类型与语义 |
| --- | --- |
| `source` | 候选的主要事实来源，含 `type`、`note`、`retrieved_at`、`license`、`is_mock`。节点可用同结构补充来源。记录日期用带偏移 ISO 8601。未取得时间或许可时对应字段为 `null`。 |
| `team_cost` | 四人承担额的总和，单位为人民币整数分。有成员费用未知时为 `null`。 |
| `score` | 可行候选必须返回 `group_score`、`min_member_score` 和按成员 ID 编排的 `members`。每人含 `coverage`、`matched_tags`、`unmatched_tags`、`used_neutral_score`。不可行或缺项候选用 `null`。 |

覆盖分是本人命中兴趣的权重除以有效兴趣总权重，无有效兴趣用 `0.5` 并标记 `used_neutral_score: true`。群体分为四人等权平均，最低成员分为四人最低值。分数范围为 `0` 到 `1`。协议对外公布的分数按四舍五入保留至多六位小数。候选按公布的群体分降序、公布的最低成员分降序、整程分钟数升序、团队总费用升序、候选 ID 字符串升序排列。未通过的候选随后按 ID 升序返回。候选解释只展示核准的命中和未命中项，完整个人表单保留在服务端。

### 2.8 投票与改投

`PUT /rooms/r-demo/votes/me`。服务用 Bearer 凭证识别投票人。每名成员每批次保留一张当前票。`candidates` 阶段只接受当前批次的 `feasible` 候选。改投替换原票。重复提交当前票返回当前快照且保持计数，在选定冻结后仍可读取这份成功结果。冻结后请求改到另一候选返回 `409 INVALID_PHASE`。同一成员的 App 等待本次请求结果或刷新后再提交下一次改投。

```json
{ "candidate_batch_id": "b01", "candidate_id": "c02" }
```

成功返回 `200 OK` 和当前快照。四人投满后，推荐取票数最高者。同票以本批已公布的 `score.group_score` 降序排列，再按候选 ID 升序取首项。推荐只读，实际选择以 `selected_plan` 为准。最后一票与选定、改投与选定在事务内重查阶段和票数。

### 2.9 返回收集

`POST /rooms/r-demo/reopen`。发起人从 `candidates` 或 `confirming` 返回 `collecting`，提交要结束的当前批次。

```json
{ "candidate_batch_id": "b01" }
```

成功返回 `200 OK` 和更新后的快照。`collection_round` 加 `1`。四份提交、成员身份及偏好修订号保留。`candidate_batch`、`voting`、`selected_plan`、`locked_plan` 和 `confirmation_progress` 均为 `null`，`candidates` 为 `[]`。旧批次、投票和确认在服务端留历史。重试刚结束的批次且房间仍在本轮 `collecting` 时，返回当前快照且轮次保持原值。后续发布的批次使用新 ID，收到旧批次投票、选定或返回收集请求时返回 `409 STALE_CANDIDATE_BATCH`。

### 2.10 四人联调示例

实际服务联调使用 D 的 `lzu-poi-1.0.0` 数据包。房间日期选择 `2026-12-05`，四人可用时间均覆盖北京时间 13:30–17:00，个人预算至少 8000 分，并接受地铁、公交、打车、步行和自行车。按下方流程从实际快照读取候选 ID。模拟耗时与金额仅适用于数据包指定时窗，其他日期发布时会返回空候选和说明。[演示路线](../data/demo_routes.json) · [数据质检](../reports/week3-data-quality.md)

以下使用固定样例 1.1 的 `r-demo`。四名成员各带自己的凭证，按第 2.3 节首次提交后，`preference_revision` 为 `4`。发起人按第 2.7 节发布。以下为 `GET` 返回的新增字段摘录，假定四人已投完，`m01` 和 `m02` 投 `c02`，`m03` 和 `m04` 投 `c03`，`c02` 群体分较高。

```json
{
  "collection_round": 1,
  "preference_revision": 4,
  "candidate_batch": {
    "candidate_batch_id": "b01",
    "preference_revision": 4,
    "input_hash": "example-input-hash",
    "dataset_version": "demo-1.1",
    "planner_version": "simulated-pool-1",
    "feasible_count": 2,
    "summary_message": "当前只有 2 个可行候选，摄影体验方案超过一位成员的预算。"
  },
  "voting": {
    "status": "open",
    "voted_count": 4,
    "required_count": 4,
    "counts": { "c02": 2, "c03": 2 },
    "my_candidate_id": "c02",
    "recommended_candidate_id": "c02"
  },
  "selected_plan": null,
  "locked_plan": null,
  "confirmation_progress": null
}
```

同一快照中 `candidates` 数组里的 `c02` 如下。节点、费用和六字段检测结果对应样例 1.1，兴趣评分和来源许可用于说明第三周联调数据的格式。

```json
{
  "candidate_id": "c02",
  "display_name": "广场与展览",
  "window": { "start": "2026-11-21T13:30:00+08:00", "end": "2026-11-21T17:00:00+08:00" },
  "cost_per_member": { "m01": 6400, "m02": 6400, "m03": 6400, "m04": 6400 },
  "team_cost": 25600,
  "nodes": [
    { "node_id": "c02-n01", "start": "2026-11-21T13:30:00+08:00", "end": "2026-11-21T14:00:00+08:00", "kind": "transit", "transport": "metro" },
    { "node_id": "c02-n02", "start": "2026-11-21T14:00:00+08:00", "end": "2026-11-21T15:00:00+08:00", "kind": "activity", "place_tag": "plaza", "indoor": false },
    { "node_id": "c02-n03", "start": "2026-11-21T15:00:00+08:00", "end": "2026-11-21T16:30:00+08:00", "kind": "activity", "place_tag": "gallery", "indoor": true },
    { "node_id": "c02-n04", "start": "2026-11-21T16:30:00+08:00", "end": "2026-11-21T17:00:00+08:00", "kind": "transit", "transport": "metro" }
  ],
  "source": {
    "type": "simulated",
    "note": "团队固定演示样例 1.1",
    "retrieved_at": "2026-11-14T00:00:00+08:00",
    "license": null,
    "is_mock": true
  },
  "score": {
    "group_score": 0.5,
    "min_member_score": 0,
    "members": {
      "m01": { "coverage": 0, "matched_tags": [], "unmatched_tags": ["photo"], "used_neutral_score": false },
      "m02": { "coverage": 1, "matched_tags": ["outdoor"], "unmatched_tags": [], "used_neutral_score": false },
      "m03": { "coverage": 1, "matched_tags": ["exhibition"], "unmatched_tags": [], "used_neutral_score": false },
      "m04": { "coverage": 0, "matched_tags": [], "unmatched_tags": ["craft"], "used_neutral_score": false }
    }
  },
  "rule_result": {
    "candidate_id": "c02",
    "fixture_version": "1.1",
    "input_fingerprint": "0c83fee6",
    "status": "feasible",
    "reasons": [],
    "missing_fields": []
  }
}
```

| 动作 | 验收结果 |
| --- | --- |
| `m01` 重试投 `c02`，再在选定前改投 `c03` | 重试仍为 `2:2`，改投后为 `1:3` 且仍有四人投票。 |
| `m01` 按第 2.5 节选 `c02`，四人按第 2.6 节确认 `c02/v1` | 可选票数较低的可行候选，选定后票冻结、确认从 0/4 起算。第四次确认后四端读到相同 `locked_plan`。 |
| `m01` 以 `expected_plan_version: "v1"` 改选 `c03` | 获得 `v2` 且确认清零。旧 `c02/v1` 确认返回 `STALE_PLAN_VERSION`。 |
| `m01` 返回收集，`m02` 实际修改预算，再发布 | 收集轮次为 `2`、偏好修订为 `5`，新批次从零票开始。旧轮次发布返回 `STALE_PLANNING_INPUT`，旧 `b01` 票返回 `STALE_CANDIDATE_BATCH`，下次选定从 `v3` 起。 |
| 重启同一服务后用原凭证刷新 | 当前批次、票、计划版本和确认状态保持，旧请求仍按同一规则判定。 |

### 2.11 自然语言抽取个人偏好草稿

`POST /rooms/{room_id}/preferences/me/extract` 使用房间成员本人的 Bearer 凭证。请求体只有 `text`，去掉首尾空白后允许 1–2000 个 Unicode 字符。服务端从房间读取 `trip_date`、`timezone` 和 `collection_round`，仅在 `collecting` 阶段接受请求。

抽取只向当前成员返回草稿。房间提交人数、保存的偏好、`preference_revision`、候选批次和计划版本保持原值。客户端收到响应后核对房间、成员、收集轮次和当前编辑操作，再展示草稿。用户手动补答和确认后，使用第 2.3 节保存完整表单。

`schema_version` 标识响应结构，`extraction.mode` 为 `model` 或 `mock`。`model_version` 在模拟时为 `null`，`prompt_version` 标识所用提示版本。`request_id` 用于查运行记录，日志仅记录请求号、耗时、结果和版本等信息。

建议使用 Python 3.13，在[后端运行说明](week2-backend-run.md)的启动命令前设置环境变量。服务启动时读取配置。

- 使用固定样例联调时，在 PowerShell 设置 `$env:TONGXING_EXTRACT_MODE = 'mock'`。日期须为 `2026-12-05`，请求文字须匹配[七条合成输入](../schemas/preference-draft-cases.json)中的 `source_text`。其他文字或日期返回 `503 EXTRACTION_UNAVAILABLE`，详情中的 `reason` 为 `provider_unavailable`，可用来验证手填回退。
- 默认 `model` 模式使用支持 Chat Completions JSON 对象输出的服务。`TONGXING_EXTRACT_URL` 填完整请求地址，`TONGXING_EXTRACT_MODEL` 填模型版本，需要鉴权时由后端环境提供 `TONGXING_EXTRACT_API_KEY`。模型接收提示词、房间日期、时区和本次输入。调用总超时为 15 秒。缺少地址或模型时，抽取返回 `503 EXTRACTION_UNAVAILABLE`，详情中的 `reason` 为 `provider_unavailable`，手填仍可用。

- `fields` 记录每个字段的 `state`。四态为 `resolved`（已明确）、`missing`（未提及）、`ambiguous`（含糊）、`conflict`（冲突）。五个必填字段始终在 `fields` 中出现，未提及的可选字段允许省略。`resolved` 字段带有规范化的 `value`，并须经服务端规则校验；其值与 `draft` 对应字段相同。`ambiguous` 或 `conflict` 字段可带部分或矛盾的 `value`，`missing` 不带值。
- `draft` 沿用 `PreferencesRequest` 的字段名和规范值，只包含状态为 `resolved` 的字段。未提禁忌时，`taboo_tags` 的状态为 `missing`，并返回 `TABOO_MISSING` 追问。明确无禁忌时，状态为 `resolved`，且草稿值为 `[]`。
- `issues[].field` 用 JSON Pointer 指向字段。如 `/fields/budget_cap` 定位预算字段，`/fields/available_windows/value/0/end` 定位第一段结束时间。每条问题需包含 `field`、`code` 和 `question`，可附 `options` 和 `evidence`。交通选项用规范交通码，界面映射成对应的中文标签。证据仅取本次输入片段，字段未出现时可为 `null`，仅随本人响应返回。
- `status=ready` 要求五个必填字段都已校验，且追问为空。`status=needs_clarification` 表示存在待回答的问题。成员仍需主动核对并保存。正式保存的错误仍沿用第 5 节的点分路径。

**交通枚举。** “交通都可以”“公交地铁都行”保留 `TRANSPORT_VAGUE`，不可展开成所有方式。“只接受公交和地铁”可保留这两项。“自行车和步行都可以”一类带有“都行、都可以、均可”的肯定句，只有在状态为 `resolved`、原文证据明确分隔至少两种方式、列举的集合与规范化后的值完全一致时才免追问。只核对模型已有值，不凭片段补选。未识别码返回 `TRANSPORT_UNKNOWN`，歧义或冲突仍需追问。

交通证据须来自成员本次输入。服务核对证据中的交通方式与模型给出的集合，并检查原文中紧跟证据的枚举数量、常见否定和排除表达。证据为空、找不到对应片段、选项不符或发现此类矛盾时，返回 `TRANSPORT_VAGUE` 并从 `draft` 省略该字段。客户端应保留输入，请本人重新选择。手填保存接口沿用原有规则。

| 成员输入 | 模型选项 | 预期 |
|---|---|---|
| 我这次步行与打车均可 | 步行、打车 | 保留两项 |
| 步行和打车这2种都可以 | 步行、打车 | 数量与集合一致。中文“两”与数字“2”均可，片段末尾可带逗号 |
| 只接受步行 | 步行、打车 | 证据不支持打车，追问 |
| 步行与打车均可，但我不能打车 | 步行、打车，证据只截前半句 | 后半句否定打车，追问 |
| 步行与打车这3种均可 | 步行、打车，证据只截“步行与打车” | 数量不符，追问 |
| 我不能打车但可以乘地铁 | 地铁，证据为“可以乘地铁” | 保留地铁 |

“骑车、单车、走路、出租车、公共汽车”仅帮助核对原文，不增加新的提交码。分句和否定匹配仍可能误读复杂转折、指代或地名，必须由本人核对后主动保存。

**地点禁忌。** 未提及为 `missing` 和 `TABOO_MISSING`。提到但无法映射为地点类型时，未知词仍在值中或模型给出 `ambiguous` 和空值，均返回 `TAG_UNKNOWN`，定位到 `/fields/taboo_tags`。证据必须来自本次原文。明确无禁忌才允许带原文依据的空数组。两种追问的字段相同，需单独检查原因码。

**预算。** 完全没提预算时，金额与口径分别在 `/fields/budget_cap` 和 `/fields/budget_basis` 返回 `FIELD_MISSING`。已提到预算但整组计价、未计入交通费或口径未确认时，`BUDGET_SCOPE_UNCLEAR` 仍定位到 `/fields/budget_cap`。金额与口径经成员核对后再提交。

[字段草稿 Schema](../schemas/preference-draft.schema.json) 定义模型中间结构 `1.0`、四态、规范值和 11 个原因码。[接口响应 Schema](../schemas/preference-draft-response.schema.json) 定义响应 `preference-draft-v1`，通过相对引用复用字段定义。草稿中的缺项带 `value: null`，响应中的缺项只返回 `state`。D 的标准答案保留 `exact`，与已明确的 `resolved` 对应。追问按标注的 `follow_ups` 核对。预算口径问题的界面路径指向金额控件，评测时按 `BUDGET_SCOPE_UNCLEAR` 映射为 `budget_basis`。

| 原因码 | 适用情形 |
| --- | --- |
| `FIELD_MISSING` | 必填字段整项缺失 |
| `TIME_INCOMPLETE` | 只给出时间窗的一端，或起止时间不明确 |
| `TIME_REVERSED` | 结束时间早于或等于开始时间 |
| `DATE_CONFLICT` | 文本日期与房间日期不一致 |
| `BUDGET_UNIT_UNCLEAR` | 金额单位不明确 |
| `BUDGET_SCOPE_UNCLEAR` | 未确认是个人上限且包含往返交通 |
| `TRANSPORT_VAGUE` | 交通方式未明确，例如交通都行 |
| `TRANSPORT_UNKNOWN` | 有无法映射到码表的交通方式 |
| `TABOO_MISSING` | 未提及禁忌 |
| `TABOO_CONFLICT` | 禁忌与必去标签冲突 |
| `TAG_UNKNOWN` | 已提到地点偏好，但无法确定对应的标签 |

以下两个样例可在演示房间日期 `2026-12-05`、时区 `Asia/Shanghai` 下使用 `mock` 模式复跑。请求号、房间号和成员号按实际调用生成。

**样例一 · 完整输入**

```json
{
  "text": "下午一点半到五点，预算上限8000分含往返交通，地铁，无禁忌。"
}
```

`200 OK`

```json
{
  "request_id": "extract-demo-01",
  "schema_version": "preference-draft-v1",
  "context": {
    "room_id": "r-demo",
    "member_id": "m01",
    "trip_date": "2026-12-05",
    "timezone": "Asia/Shanghai",
    "collection_round": 1
  },
  "extraction": {
    "mode": "mock",
    "model_version": null,
    "prompt_version": "preference-extract-v3"
  },
  "status": "ready",
  "fields": {
    "available_windows": {
      "state": "resolved",
      "value": [
        {
          "start": "2026-12-05T13:30:00+08:00",
          "end": "2026-12-05T17:00:00+08:00"
        }
      ]
    },
    "budget_cap": {
      "state": "resolved",
      "value": 8000
    },
    "budget_basis": {
      "state": "resolved",
      "value": {
        "includes_transport": true,
        "scope": "per_person",
        "share_rule": null
      }
    },
    "allowed_transport": {
      "state": "resolved",
      "value": [
        "metro"
      ]
    },
    "taboo_tags": {
      "state": "resolved",
      "value": []
    },
    "must_visit_tags": {
      "state": "resolved",
      "value": []
    },
    "interest_tags": {
      "state": "resolved",
      "value": []
    },
    "interest_weight": {
      "state": "resolved",
      "value": {}
    },
    "walk_tolerance": {
      "state": "resolved",
      "value": 0
    },
    "declared_level": {
      "state": "resolved",
      "value": {}
    }
  },
  "draft": {
    "available_windows": [
      {
        "start": "2026-12-05T13:30:00+08:00",
        "end": "2026-12-05T17:00:00+08:00"
      }
    ],
    "budget_cap": 8000,
    "budget_basis": {
      "includes_transport": true,
      "scope": "per_person",
      "share_rule": null
    },
    "allowed_transport": [
      "metro"
    ],
    "taboo_tags": [],
    "must_visit_tags": [],
    "interest_tags": [],
    "interest_weight": {},
    "walk_tolerance": 0,
    "declared_level": {}
  },
  "issues": []
}
```

**样例二 · 需要追问**

```json
{
  "text": "我大概下午一点半开始，预算总共80元，交通都行，其他没想好。"
}
```

`200 OK`

```json
{
  "request_id": "extract-demo-02",
  "schema_version": "preference-draft-v1",
  "context": {
    "room_id": "r-demo",
    "member_id": "m02",
    "trip_date": "2026-12-05",
    "timezone": "Asia/Shanghai",
    "collection_round": 1
  },
  "extraction": {
    "mode": "mock",
    "model_version": null,
    "prompt_version": "preference-extract-v3"
  },
  "status": "needs_clarification",
  "fields": {
    "available_windows": {
      "state": "missing"
    },
    "budget_cap": {
      "state": "ambiguous"
    },
    "budget_basis": {
      "state": "missing"
    },
    "allowed_transport": {
      "state": "ambiguous"
    },
    "taboo_tags": {
      "state": "missing"
    },
    "must_visit_tags": {
      "state": "resolved",
      "value": []
    },
    "interest_tags": {
      "state": "resolved",
      "value": []
    },
    "interest_weight": {
      "state": "resolved",
      "value": {}
    },
    "walk_tolerance": {
      "state": "resolved",
      "value": 0
    },
    "declared_level": {
      "state": "resolved",
      "value": {}
    }
  },
  "draft": {
    "must_visit_tags": [],
    "interest_tags": [],
    "interest_weight": {},
    "walk_tolerance": 0,
    "declared_level": {}
  },
  "issues": [
    {
      "field": "/fields/available_windows",
      "code": "TIME_INCOMPLETE",
      "question": "请给出完整的开始和结束时间，例如下午一点半到五点半。",
      "evidence": "大概下午一点半开始"
    },
    {
      "field": "/fields/budget_cap",
      "code": "BUDGET_SCOPE_UNCLEAR",
      "question": "请确认预算是个人上限并包含往返交通。",
      "evidence": "预算总共80元"
    },
    {
      "field": "/fields/allowed_transport",
      "code": "TRANSPORT_VAGUE",
      "question": "请确认可以接受哪些交通方式。",
      "options": [
        "metro",
        "bus",
        "taxi",
        "walk",
        "bicycle"
      ],
      "evidence": "交通都行"
    },
    {
      "field": "/fields/taboo_tags",
      "code": "TABOO_MISSING",
      "question": "有没有不去的场所类型？没有可以回答无。",
      "evidence": null
    }
  ]
}
```

**边界示例 · 时间冲突**

“下午五点到一点半有空”使 `fields.available_windows.state=conflict`。响应保留冲突时间以供修改，`draft` 省略这一项。

```json
{
  "field": "/fields/available_windows/value/0/end",
  "code": "TIME_REVERSED",
  "question": "结束时间必须晚于开始时间，请确认正确的起止时间。",
  "evidence": "下午五点到一点半有空"
}
```

**样例三 · 抽取服务暂时不可用**

再次提交样例一的请求时，若本轮上游调用超时，返回 `503 EXTRACTION_UNAVAILABLE`。客户端保留输入，可重试或切换手填。`details.reason` 还可为 `rate_limited`、`invalid_output` 或 `provider_unavailable`。

```json
{
  "error": {
    "code": "EXTRACTION_UNAVAILABLE",
    "message": "暂时无法抽取，请稍后重试或手动填写。",
    "details": {
      "request_id": "extract-demo-03",
      "reason": "timeout"
    }
  }
}
```

无效凭证、跨房间凭证和空白或超长文本分别沿用 `401 MEMBER_TOKEN_INVALID`、`403 FORBIDDEN` 和 `422 INVALID_INPUT`。房间已结束收集时返回 `409 INVALID_PHASE`。若调用期间重新开始收集，返回 `409 STALE_COLLECTION_ROUND`，`details` 包含 `request_id`、`requested_collection_round` 和 `current_collection_round`，客户端刷新快照后可用保留的文字重新抽取。

```json
{
  "error": {
    "code": "STALE_COLLECTION_ROUND",
    "message": "房间已进入新的收集轮次，请刷新后重新抽取。",
    "details": {
      "request_id": "extract-demo-04",
      "requested_collection_round": 1,
      "current_collection_round": 2
    }
  }
}
```

## 2.12 第五周路线与发布快照

所有请求沿用成员 Bearer 凭证。固定数据为 `lzu-poi-1.0.0`，房间业务时区为 `Asia/Shanghai`。用[允许公交的四人输入](../fixtures/week5-room-input.json)发布并选择市博到图书馆线。第四周仅地铁和步行的回归表单仍单独使用。

`POST /rooms/{room_id}/routes/lookup` 查询单段参考报价，允许四位成员调用，不改变候选或已锁定的计划。

```json
{
  "from_id": "campus-lzu-chengguan-west",
  "to_id": "poi-lanzhou-museum",
  "departure": "2026-12-05T13:30:00+08:00",
  "mode": "metro",
  "dataset_version": "lzu-poi-1.0.0"
}
```

| 200 响应 | 客户端处理 |
| --- | --- |
| `status=ok`，`mode=online` | 显示返回的 `segment`。仍按 `source.is_mock` 标识测试数据 |
| `mode=offline_simulated` | 默认数据源，仅展示模拟估计与有效范围 |
| `mode=offline_fallback` | 上游超时、无路线、失效或字段不完整。显示 `reason` 和此次离线来源 |
| `status=unavailable`，`segment=null` | 日期或版本不符、无覆盖。提示核对日期、方向、方式及有效时窗，保留未知值 |

只有起点、终点、交通方式、数据版本一致且从出发到到达都在有效窗内的路段可以使用。超时后若没有覆盖，返回 `reason=no_coverage`、`upstream_reason=timeout`。示例见[实跑记录的 lookup](../reports/week5-service-evidence.json)。

新发布的可行候选在 `candidates[].route` 保存规划器同一数据包的有向路段和活动明细。生成时核对时刻连续、返程终点、逐人费用和团队合计。候选、确认、开始和导出均引用已归档批次。新估价不覆盖本批次。若要改变计划，须在开始前退回收集并重新提议，或在执行中走后续变更流程。

- `route.node_order`、`timeline[].node_id`、`place_id` 或 `segment_id` 对应地点顺序、计划节点及来源记录。用 `from_id`、`to_id` 识别方向。当前无已核实坐标及底图，按顺序显示路线示意，保留“非实测导航”标识，不推测坐标系。
- `duration_minutes`、`amount_cents`、`basis` 给出用于计算的分钟、人民币分和分摊口径。组费按成员 ID 升序分摊余分。交通模拟值已经包括必要等候和换乘，不另加一遍。实际耗时或票价未知时对应 `actual_*` 保持空值。
- `source.source_ids` 可查[来源索引](../data/sources.json)。`updated_at` 为来源更新时间，未知时为空。`reviewed_on` 为资料查阅日，`retrieved_at` 为本次读取时间。地图署名与许可需按实际供应商另核。
- 可选在线报价由服务端配置 `TONGXING_ROUTE_URL` 和 `TONGXING_ROUTE_API_KEY`。仅向配置地址 POST 上述五个字段，超时 4 秒。统一报价结构见 [RouteQuote](../backend/routes.py)。没有配置时默认离线。独立测试进程可用 `TONGXING_ROUTE_MODE=timeout` 或 `no_route` 注入故障，客户端不能指定上游或故障模式。

## 2.13 行程启动与导出

`POST /rooms/{room_id}/start` 只接受当前 `candidate_id` 和 `version`。发起人须持有本人凭证。事务内核对本批候选、当前版本、四位独立成员的确认记录及阶段。成功返回完整房间快照，阶段为 `executing`。同一版本的重复或并发启动只记录一次，重新打开服务可读回同一 `started_by`、`started_at` 和路线。

`active_plan` 含原计划引用、批次、数据版本、名称、起止、节点、费用、来源与固定路线。升级前的已发布批次若没有分段则 `route=null`，端上仍按原节点显示。开始后不得改选或重收集。普通成员启动返回 403，未集齐四人返回 409 `CONFIRMATIONS_PENDING`，旧计划返回 409 `STALE_PLAN_VERSION`。

1. `POST /rooms/{room_id}/exports/preview` 携带 `candidate_id`、`version` 和 `kind`。日历用 `calendar`，复制通知用 `notification`。每个成员可读取本人的预览，包含 `preview_id`、标题、起止、时区、集合地点及路线摘要。开始前核当前锁定版，执行时核当前生效版。
2. 取消即丢弃预览。单独确认对应动作后，向 `POST /rooms/{room_id}/exports/confirm` 重发上述三个字段，并带 `preview_id` 和布尔值 `confirmed: true`。接口重新鉴权、核对版本和用途，返回 `media_type` 和 `content`。只有确认成功且仍是本次操作才允许客户端写入。超时、取消、切换成员或收到 409 时终止写入，刷新后重新预览。
3. 日历为 UTF-8 iCalendar，事件起止使用 UTC，客户端按原文写入 .ics。通知为注明北京时间的纯文本。服务只返回内容，不创建文件、不修改剪贴板、不代发消息。两种操作均不改房间。

## 3. 第六周行程变更

[联调步骤](week6-backend-handoff.md) · [三类响应及前后快照节选](../fixtures/week6-change-previews.json) · [HTTP 复验摘要](../reports/week6-backend-http.json)

沿用 `/api/v0.1/rooms/{room_id}` 前缀和成员凭证。四人确认同一版后，发起人先调用第 2.13 节的 `/start`。所有成员均可读取房间快照，只有发起人可以提交下列三个操作。模拟日期为 2026-12-05，时区 Asia/Shanghai，费用为整数分。

### 3.1 预览

`POST /changes/preview`。只提交当前生效版本和一个事件。服务端从已保存的计划、四人限制和同批数据复算，拒绝客户端传入角色、替代路线、费用或校验结论。

```json
{
  "base_version": "v1",
  "event": {
    "event_id": "E01",
    "type": "rain",
    "window": {"start": "2026-12-05T13:50:00+08:00", "end": "2026-12-05T15:00:00+08:00"},
    "source": {"type": "simulated", "note": "出发前模拟预报", "retrieved_at": "2026-12-05T13:20:00+08:00"}
  }
}
```

- 三类事件均需非空编号、有效时间窗和模拟来源。时间必须带偏移量。演示时以来源的 `retrieved_at` 作为模拟触发时刻，另存服务器实际操作时间。触发前已经开始的节点不可改写。
- `rain` 只命中与雨窗有正时长交集的户外活动。兼容旧请求字段 `rain_event`，不得与 `event` 同传。
- `closure` 另带 `place_id`，按地点 ID 和时间交集定位。 `delay` 另带有向 `segment_id` 和正整数 `delay_minutes`，只作用于对应方向和时段。
- [共用请求与独立预期](../fixtures/week6-change-cases.json)中，`feasible` 使用水车线，`infeasible` 另建市博线房间，`inactive` 在取消后重放。另有端点相接、闭馆和延误 10 分钟。成员表沿用 `fixtures/week5-room-input.json`，仅按分组替换兴趣。独立测试每次从指定候选的 v1 开始，实际操作必须读回当前版本。

成功返回 HTTP 200，包含 `room_id`、`phase` 和 `preview`。有可行建议时进入 `change_pending`，快照中的 `pending_change` 等于本次 `preview`。一个房间只能有一份有效预览。未决期间地图、费用及导出继续读取 `active_plan`。

| 预览字段 | 含义 |
| --- | --- |
| `preview_id`、`candidate_id`、`base_version`、`can_apply` | 唯一预览编号、原候选、原版本及能否批准。只有复检通过才生成预览编号。 |
| `event`、`rain_event` | 规范事件，降雨时另保留原字段。 |
| `affected_node_ids`、`dependent_node_ids` | 直接命中和因依赖需要复算的原节点。 |
| `changed_node_ids`、`unchanged_node_ids` | 建议实际替换或移除、原样保留的节点。建议不可用时，实际执行版全部保留。 |
| `replacement` | 建议的完整 `nodes`、`window`、`route`、`display_name`、`cost_per_member`、`team_cost`，不预分配版本。主替换为 `replaces` 和 `node`。旧到新 ID 见 `node_mapping`，删除时对应 null，新增见 `added_node_ids`。 |
| `replacement.delta_minutes`、`delta_per_member`、`delta_team_cost` | 整程时长差、逐人费用差和全组费用差，均按建议减原值。 |
| `reason_code`、`reason`、`rule_result` | 处理原因和整程复检结果。缺数据或无影响时可无规则结果。 |

无影响、条件不足、无替代或复检不通过仍返回 200，`phase=executing`、`can_apply=false`、`preview_id=null`、`replacement=null`，不保存待批建议。客户端展示原因，隐藏批准按钮。

### 3.2 取消与批准

`POST /changes/cancel` 或 `POST /changes/apply` 只接受同一份请求体。示意编号 `p1` 必须换成本次服务返回值。批准须由发起人明确操作，超时先刷新房间。

```json
{"preview_id": "p1", "base_version": "v1"}
```

- 取消成功返回 `room_id`、`phase: "executing"`、`retained_plan: {"candidate_id":"w2-3730d66a","version":"v1"}` 和 `pending_change: null`。重放同一编号失败。
- 批准成功返回 `room_id`、`phase: "executing"`、`applied_plan: {"candidate_id":"w2-3730d66a","version":"v2"}`、`replaced_node_ids`、`replacement_node_ids` 和 `pending_change: null`。四人刷新后以新版 `active_plan` 为准，已打开的旧版导出需要重开。
- 原候选和旧版 4/4 确认保留。新版的 `selected_plan` 与 `locked_plan` 指向同一新引用，`confirmation_progress` 使用 `organizer_change`、空确认列表和要求人数 0。端上显示“发起人已批准变更”。`change_history` 按决定顺序列出事件、预览编号、前后版本、原确认、操作人、时间、理由和变更节点。

### 3.3 错误与恢复

| HTTP | 错误码 | 处理 |
| --- | --- | --- |
| 401 / 403 | `MEMBER_TOKEN_INVALID` / `FORBIDDEN` | 核对身份，普通成员仅刷新读取。 |
| 409 | `INVALID_PHASE` / `CHANGE_PENDING` | 先进入执行，或先处理唯一未决建议。 |
| 409 | `STALE_PLAN_VERSION` | 版本已更新。丢弃旧建议和导出预览，按当前版重新操作。 |
| 409 | `PREVIEW_INACTIVE` | 同版预览已取消、无效或编号不符。刷新后按最新状态处理。 |
| 422 | `INVALID_INPUT` | 核对事件类型、字段、时区、时间顺序和延误分钟。 |
| 503 | `STORAGE_BUSY` / `STORAGE_UNAVAILABLE` | 等待响应头建议的时长，再只读刷新。未核实结果前不补发批准。 |

旧编号重放的示例响应如下。

```json
{
  "error": {
    "code": "PREVIEW_INACTIVE",
    "message": "此预览已经取消或失效，请按当前计划重新预览。",
    "details": {
      "preview_id": "p1", "base_version": "v1",
      "current": {"candidate_id": "w2-3730d66a", "version": "v1"}
    }
  }
}
```

## 4. B 的候选结果

服务端用房间四人的最新提交和同批候选运行 B 的检测器，保留原始六字段。可行性 `status` 有三种：`feasible` 可选；`infeasible` 展示 `reasons`；`incomplete` 展示 `missing_fields` 并引导补填。缺项优先于硬冲突，原因和缺项数组可为空。相邻或重叠的同一人时间窗先合并，多人交集只保留正时长；活动时间必须完整落入某一共同窗。

例如，`candidates` 中 `c01` 的 `rule_result`：

```json
{
  "candidate_id": "c01",
  "fixture_version": "1.1",
  "input_fingerprint": "dec2d3c4",
  "status": "infeasible",
  "reasons": [
    {
      "rule_id": "R-BUD-01",
      "member_ids": ["m01"],
      "field": "cost_per_member.m01",
      "actual": 8100,
      "threshold": 8000,
      "message": "m01 承担 81 元，超过上限 80 元 1 元"
    }
  ],
  "missing_fields": []
}
```

`reasons` 中的 `actual`、`threshold` 随规则返回，客户端允许省略；金额仍以分为单位。`missing_fields` 的每项含 `member_id`（行程级缺项为 `null`）、`field` 和 `rule_id`，例如 `{"member_id":"m01","field":"budget_basis","rule_id":"R-DATA-02"}`。`input_fingerprint` 由 B 生成，以上为示例值；它标识检测输入，`fixture_version` 标识共享样例格式，只有状态机的 `version` 用于确认或应用变更。

下面是完整的 `incomplete` 结果：在共享样例 1.1 中移除 `m01.budget_basis`，调用 `detect(fixture, "c01")`。虽然 c01 同时存在预算超限，缺项阶段优先返回补填信息，`reasons` 必须为空。

```json
{
  "candidate_id": "c01",
  "fixture_version": "1.1",
  "input_fingerprint": "d20f5e6b",
  "status": "incomplete",
  "reasons": [],
  "missing_fields": [
    { "member_id": "m01", "field": "budget_basis", "rule_id": "R-DATA-02" }
  ]
}
```

这是直接调用 B 的完整检测结果，可通过[本次核验数据](evidence/2026-11-20-python-and-apk-check.json)复核；指纹不可拿去匹配其他样例或整池结果。HTTP 表单入口会先拦截缺项；若导入的数据或候选检测仍返回 `incomplete`，读取快照时展示该结果，选择它时返回 `409 CANDIDATE_NOT_FEASIBLE` 并保留检测详情。三种情形区分如下：

| 情形 | 响应与后续动作 |
| --- | --- |
| 提交表单缺项或格式非法 | `422 INVALID_INPUT`，保留上一次有效提交，用 `details.fields` 定位并补填。 |
| 读取候选检测结果为 `incomplete` | 快照成功返回 200，候选带上述完整 `rule_result`，不允许进入最终确认。 |
| 投票或选定 `incomplete` 或 `infeasible` 候选 | `409 CANDIDATE_NOT_FEASIBLE`，展示缺项或硬冲突，由发起人返回填报或改选。 |

`R-TIME-01` 对越过首尾边界的时间可附 `actual` 和 `threshold`。候选跨过共同窗中间的空档时，这两个字段可能缺省，客户端仍须展示规则原因。当前检测器共有 7 个输出规则 ID，同一成员的可用窗合并发生在求交前。替代行程节点缺 `start` 时，`detect_trip` 在 `main@0fb9a23` 已复验返回 `incomplete` 和结构化缺项，详见[验收记录](week1-demo.md)。

降雨替代保存在行程版本的覆盖记录中。服务端展开节点、重算全程窗及逐人费用，再把完整行程交给同一个检测器（`detect_resolved`）。只有该结果为 `feasible` 的预览才能应用。

## 5. 错误与重试

错误对象包含稳定的 `code`、可展示的 `message` 和结构化 `details`（无信息时为 `{}`）。FastAPI 校验错误也映射到这个结构。客户端按 `code` 分支处理。

| HTTP | `code` | App 处理 |
| --- | --- | --- |
| 401 | `MEMBER_TOKEN_INVALID` | 缺少或无法识别凭证，提示恢复当前身份或联系发起人。 |
| 403 | `FORBIDDEN` | 凭证属于其他房间，或成员没有该动作权限；提示由正确成员或发起人操作。 |
| 404 | `ROOM_NOT_FOUND` / `INVITE_NOT_FOUND` / `CANDIDATE_NOT_FOUND` | 房间、邀请码或候选不存在；检查邀请码或刷新房间。 |
| 409 | `ROOM_FULL` / `INVALID_PHASE` / `MEMBERS_PENDING` / `CONFIRMATIONS_PENDING` | 提示实际阶段、人数或缺少确认，刷新进度。 |
| 409 | `CANDIDATE_NOT_FEASIBLE` | `details.rule_result` 带完整检测结果，按原因提示换方案或请发起人退回补填。 |
| 409 | `VOTES_PENDING` | 选定时票数未达 4/4。`details` 带 `voted_count` 和 `required_count`，刷新投票进度。 |
| 409 | `STALE_PLANNING_INPUT` | 规划输入在请求前或计算期间更新。`details` 带 `requested` 和 `current`，两者各含 `collection_round` 和 `preference_revision`。若两者相同，表示数据或算法在计算期间更新。刷新后按当前资料发布。 |
| 409 | `STALE_CANDIDATE_BATCH` | 批次已过期。`details` 带 `requested_candidate_batch_id` 和 `current_candidate_batch_id`，当前无批次时后者为 `null`。刷新后查看新批次。 |
| 409 | `STALE_COLLECTION_ROUND` | 抽取期间已返回收集并进入新轮次。`details` 带 `request_id`、`requested_collection_round` 和 `current_collection_round`。刷新房间后可用保留的原文重新抽取。 |
| 409 | `STALE_PLAN_VERSION` / `PREVIEW_INACTIVE` | 刷新当前版本，重新阅读并确认；变更需重新预览。 |
| 409 | `EXPORT_PREVIEW_MISMATCH` / `EXPORT_INCOMPLETE` | 当前成员、操作或内容不符时重新预览。缺少集合地点时先核对行程。 |
| 409 | `IDEMPOTENCY_CONFLICT` | 原幂等键与不同请求冲突；确认建立新操作后使用新键。 |
| 422 | `INVALID_INPUT` | 使用 `details.fields` 中的 `field` 和 `message` 定位表单错误，修正后可重试。例如 `{"fields":[{"field":"allowed_transport","message":"请至少选择一种可接受的交通方式。"}]}`。 |
| 503 | `STORAGE_BUSY` / `STORAGE_UNAVAILABLE` | 参考 `Retry-After` 稍后刷新，保留当前表单及建房或加入的原请求键。 |
| 503 | `PLANNING_UNAVAILABLE` | 规划器暂时不可用。保留已提交资料，刷新后可重新发布。 |
| 503 | `EXTRACTION_UNAVAILABLE` | 抽取上游超时、限流、不可用或返回无效结构。保留原文并允许重试或切换手填。`details` 带 `request_id` 和 `reason`。 |

保存个人偏好时，`allowed_transport: []` 和缺失 `budget_basis` 均返回 `422 INVALID_INPUT`。嵌套字段用点分路径，例如 `available_windows.0.end`。两项错误同时发生的示例如下。

```json
{
  "error": {
    "code": "INVALID_INPUT",
    "message": "请核对请求字段后重新提交。",
    "details": {
      "fields": [
        {
          "field": "budget_basis",
          "message": "请使用含往返交通的个人预算口径。"
        },
        {
          "field": "allowed_transport",
          "message": "请至少选择一种可接受的交通方式。"
        }
      ]
    }
  }
}
```

例如，请求确认已过期的 `c02/v1`：

```json
{
  "error": {
    "code": "STALE_PLAN_VERSION",
    "message": "计划已经更新，请刷新房间后查看当前版本。",
    "details": {
      "requested": { "candidate_id": "c02", "version": "v1" },
      "current": { "candidate_id": "c02", "version": "v2" }
    }
  }
}
```

选定时使用 `STALE_PLAN_VERSION` 的同一结构。`requested` 中的 `candidate_id` 为拟选候选，`version` 来自 `expected_plan_version`，初选为 `null`。房间当前无选定计划时 `details.current` 为 `null`。

网络中断或 5xx 时保留本地表单，显示重试。建房、加入携原键重试；个人偏好可按原内容重发；版本敏感操作先刷新房间再决定是否重发。第二周最小验收：四台手机各持一份独立成员凭证，重试加入不会占用新名额，四人各提交后都能看到相同的 4/4 和汇总，成员重新提交时计数仍为 4/4，越权请求被拒绝。

第三周写入先核对凭证、房间与角色，再检查批次或计划版本的新鲜度，以及阶段、候选归属、可行性和人数门槛。已完成的同一操作按各路由的重试语义返回当前结果。投票、选定、确认和返回收集在写入事务内重查条件后提交，任一步失败保留原有效状态。第四位成员的确认和设置 `locked_plan` 一起提交。SQLite 重启后恢复原身份、表单、批次、票、递增版本和历史。
