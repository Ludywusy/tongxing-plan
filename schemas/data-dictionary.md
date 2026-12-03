# POI、交通与费用数据字典（D 交接稿）

版本：结构 `1.0`，数据 `lzu-poi-1.0.0`。适用于兰大城关校区西区正门出发、四人半日演示。**与现有回归样例 1.1 和离线扩展 1.2 分开版本化；此数据包还未接入 API 或 Android。** B 确认规划映射、A 确认上线契约、C 确认展示后再冻结接口。

## 通用约定

- JSON UTF-8。四个数据文件顶层均含 `schema_version` 与 `data_version`。同一批次不得混用；变更值、状态或来源时一起更新数据版本和复算报告，不重用已有 ID 表示另一个实体。
- `*_id` 为稳定字符串，`source_ids` 用于事实层，`demonstration.source_id` 用于模拟层；来源索引见 [`sources.json`](../data/sources.json)。`reviewed_on` 是本次资料查阅日，`published_on` 是原文发布日期（未确认则 `null`），不等于数据仍有效。外部网页再利用许可未确认，仅做事实摘要和追溯入口，不导入图片、地图、路线几何或专有 API 响应。
- 事件时刻使用带 `+08:00` 的 ISO 8601，日期为 `YYYY-MM-DD`。常规营业用本地 `HH:MM` 与 ISO 星期 `1=周一 … 7=周日`；`24:00` 只可作为当日结束。到达须 `>= opens` 且 `< admission_cutoff`（有截止时）；游览结束须 `<= closes`，不自动跨天或等待。常规开放不等于当日营业或预约成功。
- 金额为人民币**非负整数分**、时间量为**正整数分钟**，不接受浮点或布尔代替。`null` 表示未知或字段不适用，结合状态解释；**没有记录的边不是 0 分钟，未知费用不是 0 元**。

## 来源索引 `sources.json`

`sources[]`：`id` 稳定键，`publisher` 发布者或刊载方，`url` 可追溯链接（自建模拟为 `null`），`published_on`/`reviewed_on` 日期，`supports` 说明原文支持的事实范围，`reuse_status` 为 `permission_unconfirmed` 或 `synthetic`。运营方页面仅作查询入口时，不得当作逐段耗时或票价的证据。

## POI `poi.json`

| 字段 | 解释 |
| --- | --- |
| `origin` | 校园对象：`id`、`name`、`category=campus_origin`、`location`、`coordinates`、`source_ids`；单独计数，不作为付费游览点。 |
| `pois[].id / name / category / environment` | 地点键与名称、分类标记、`indoor`/`outdoor`。按演示时实际停留区域分，不按整座综合体分。 |
| `location / coordinates / source_ids` | 文字位置、坐标（本版未核实，均为 `null`）、事实来源 ID 列表；不得以文字位置自动声称入口可导航。 |
| `opening.{status,weekdays,window,note}` | `regular_reference` 附星期和 `window`；`unknown` 或 `closure_notice` 无 `weekdays/window`，原因见 `note`。关闭公告未确认恢复时不得选为演示候选。 |
| `window.{opens,closes,admission_cutoff}` | 本地时刻；`admission_cutoff=null` 只表示没有录入独立截止值。 |
| `admission.{status,amount_cents,basis,note}` | 仅基本参观/阅览。`unknown` → `null` 且需原因；`confirmed_free` → `0`；`confirmed_paid` → 正整数（本版无）。`basis=per_person`。费用之外的预约、证件等提醒见 `access_note`（可空）。 |
| `demonstration` | 可演示点：`duration_minutes` 建议停留、`opening` 演示用窗口、`opening_status=regular_reference / simulated`、`reserve_cents`、`source_id`。真实费用未知时单列预算预留，**不覆盖 `admission`**；已有基本费用不加该项。暂停开放点整块为 `null`。模拟时间仅用于本包日期，不是日常营业承诺。 |

## 有向交通 `travel_times.json`

| 字段 | 解释 |
| --- | --- |
| `transport_codes_version` | 对应 [`transport-codes.json`](transport-codes.json)；本包使用 `metro / bus / taxi / walk`，不带别名。 |
| `segments[].id / from_id / to_id / mode` | 段 ID；端点关联 `origin.id` 或可演示的 `pois[].id`。同版 `(from_id,to_id,mode)` 唯一；反向有独立记录，不自动复用。 |
| `duration_minutes / fare / source_ids` | 事实层耗时：本版全部 `null`；没有逐段实测。`fare` 与 `admission` 同形，付费交通未查到逐段价为 `unknown/null`；纯步行 `not_applicable/0`（不购买交通）。`source_ids` 可能为空，或仅指向运营入口。 |
| `demonstration.{status,valid_from,valid_until,minutes}` | `simulated`；当前仅适用指定周六时窗，出发和抵达都须在时窗内；`minutes` 为门到门演示点值，计入该段接驳和等待占位，不是班次或上下界。未核实的实际范围不填造。 |
| `demonstration.{fare_cents,fare_basis,source_id}` | 模拟点值和口径。公交/地铁/步行 `per_person`，模拟打车为 `group_total`（整组交通费用，不承诺车型或实价）。 |

## 演示路线 `demo_routes.json` 与校验输出

- 顶层 `status=simulated`；`scenario_date`、`start`、`return_by`、`campus_id` 指定共同窗口和同一出返点；`members[]` 为匿名 `id` 和 `budget_cap_cents`。`simulated_rain.{start,end}` 仅用于比较室外**停留**，不推断接驳也能避雨。
- `routes[]` 的 `id / name / segment_ids / alternative_for` 表示候选、按序段 ID 及替代目标（基础路线为 `null`）。按照段的终点插入停留，每个地点与交通段仅计一次，最后一段必须返校。不得使用暂停开放点和不连贯的边。
- `budget_basis` 明确含去程、点间、返程、基本门票和演示预留；不含 `meal / guide / shopping`。普通个人项每人记同额，整组项以分计算 `divmod(group_total,人数)`，余下每分依成员 ID 字典序每人发一分，**每个整组账项仅入账一次**。比较预计个人花费 `cost_per_member` 与上限 `budget_cap_cents`，两者相等允许、超出 1 分不允许。不启用模拟时不产生路线总价；真实总价未知应提示待核实，不用模拟替代真实报价。
- [`validate_poi_data.py`](../scripts/validate_poi_data.py) 的 `--demo --json` 输出逐项 `charges`、`visits`、`rain_conflicts`、`returned_at` 和供 B 核对的 `candidate_projection`。后者包含 `candidate_id / window / nodes / cost_per_member / source`；附 `source.type=simulated`，只供离线约束检测，不是服务端实际候选。成员可用时间、允许交通与禁忌使用演示输入，不是真实用户偏好。
- **判定和展示**：返校时间、个人预算、时段/开放、交通连贯性是本次固定数据的检查条件。“兴趣、偏好得分”本包不计算；模拟降雨冲突单独报告，不等于 B 检测器判了不可行。候选和费用卡应同时分开展示「模拟估价」「预计个人花费」「个人预算上限」「含往返」和未知项；已确认的基本免费不能推断导览、活动或交通免费。C 实机映射待验收。
