# 第六周 · 行程开始后局部重排（B 岗规则与复检证据）

> 本报告签规则与复检结果。全部数据来自离线模拟数据包，费用与营业不是实价或当日承诺；未做真机、在线适配器与真实资料核验。

## 1. 版本与环境

| 项 | 值 |
| --- | --- |
| 数据版本 | `lzu-poi-1.0.0` |
| 路线夹具版本 | `week5-route-0.1.0` |
| 变更节点集版本 | `change-impact-nodes-1.0` |
| 映射表版本 | `node-route-map-1.0` |
| 反例集版本 | `transport-counterexamples-1.0` |
| 时区 | `Asia/Shanghai`（`+08:00`） |
| 有效场景日期 | 2026-12-05，13:30–17:00 |
| 降雨演示日期 | 2026-11-21 |
| 金额单位 | 整数分 |

`fixtures/demo-trip.json` 的场景日期是 11-21，数据包有效窗只覆盖 12-05，两者不重合。本报告据此把降雨演示全部按模拟处理，不改变基线的来源和时窗。

## 2. 开工前四项收口

| 项 | 产出 | 状态 |
| --- | --- | --- |
| 标签表确认 | `schemas/location-tags.json`，9 个规范标签 | B 侧完成，等 D 回签 |
| 候选快照与交通反例 | `reproduction/week6/week4-candidate-snapshots.json`、`reproduction/week6/transport-counterexamples.json` | 完成，回归失败项 0 |
| 节点与路段映射 | `reproduction/week6/node-route-map.json` | 完成，回归失败项 0 |
| 接 `core/change_impact.py` | `reproduction/week6/check_change_impact.py`、`reproduction/week6/change-impact-nodes.json` | 完成，回归失败项 0 |

三套候选的 6 个交通段各唯一命中一个路段 ID，3 个活动节点各命中一个 `poi_id`。用快照中的 `from_id`、`to_id`、交通方式和分钟数在 34 段里唯一匹配，活动取 `place_id`。再用 `data/poi.json` 核对显示名，ID 缺失或不一致时复验失败。

| 候选 | 去程段 | 活动地点 | 返程段 |
| --- | --- | --- | --- |
| `w2-93d032f1` | `t03b` | `poi-zhongshan` | `t03a` |
| `w2-8a15b113` | `t16b` | `poi-xiaoxihu` | `t16a` |
| `w2-6f5ed2b9` | `t04a` | `poi-lanzhou-museum` | `t04b` |

## 3. 局部重排的输入边界

保留原路线、按序段 ID、节点依赖和有效时窗。降雨或临时闭馆、延误只有在取到可核实资料并记录范围后才作为事实；否则另开明确标注的模拟变更，不改变本基线的来源和时窗。

`core/change_impact.py` 的 `analyze_rain` 接收 `itinerary`（`nodes`、`window`、`cost_per_member`）、`rain_event`、`fixture`、`replacement`。雨窗与 `indoor=false` 的活动有正时长交集才算命中，端点相接、室内活动和交通不直接命中；替代必须是带独立 ID 的室内活动；最后调 `detect_resolved` 做整程硬约束复检。

输入侧的四条边界：

| 边界 | 判定 |
| --- | --- |
| 雨事件来源 | `source.type=simulated`、`event_id`、`note`、`retrieved_at` 缺一即抛错 |
| 命中范围 | 只算明确标成户外的活动，正时长交集 |
| 替代准入 | 恰好一个受影响节点、`replaces` 匹配、新 ID 独立、kind 为 activity、indoor 为 true |
| 复检提交 | 必须提交替代后的整程时间和逐人费用，不拿原费用过预算检查 |

## 4. 变更节点展开

正向用例把 `c02-n02` 换成 `c02-n02-r1`，展开成 4 个节点。`depends_on` 按原路线顺序保留，节点依赖链不被替代打断。

| 节点 | kind | 时间 | 分钟 | 依赖 | indoor |
| --- | --- | --- | ---: | --- | --- |
| `c02-n01` | transport | 13:30–14:00 | 30 | 无 | 无 |
| `c02-n02-r1` | visit | 14:00–15:00 | 60 | `c02-n01` | true |
| `c02-n03` | visit | 15:00–16:30 | 90 | `c02-n02-r1` | true |
| `c02-n04` | transport | 16:30–17:00 | 30 | `c02-n03` | 无 |

节点行由 `algorithm/route_recheck.py` 的 `fact_status` 与三态常量判定，和第五周分段复算共用一套口径。

## 5. 事实、模拟、未知三态签名

| 维度 | 事实 status | 模拟 status | 未知落点 |
| --- | --- | --- | --- |
| 时间 | 有 `actual_duration_minutes` | `simulated` | 无实测且状态不在两表 |
| 费用 | `confirmed_free`、`not_applicable` | `simulated` | 无实测且状态不在两表 |
| 营业 | `confirmed`、`verified` | `simulated`、`regular_reference` | 无实测且状态不在两表 |

有实测值优先判 `fact`，其次按状态表判，两者都没有判 `unknown`。三态是证据等级，不是可行性三态；`feasible` / `infeasible` / `incomplete` 仍由检测器单独给出。

| 节点 | 时间 | 费用 | 营业 |
| --- | --- | --- | --- |
| `c02-n01` | simulated | simulated | 不适用 |
| `c02-n02-r1` | simulated | fact | simulated |
| `c02-n03` | simulated | fact | simulated |
| `c02-n04` | simulated | simulated | 不适用 |

活动免费写 `confirmed_free` 属事实态，只说明基本参观不收费，不能证明当日开放或已预约；营业仍是模拟。交通段没有营业状态，标为不适用而不是未知。

## 6. 有效时窗规则

| 项 | 值 |
| --- | --- |
| 有效窗 | `2026-12-05T13:30:00+08:00` ~ `2026-12-05T17:00:00+08:00` |
| 全段唯一日期 | 2026-12-05（34 段 `valid_from` / `valid_until` 一致） |
| 演示夹具日期 | 2026-11-21，不落在有效窗内 |
| 四条模拟路线 | r01/r02/r03/r04，r02 段序 `t04a/t05a/t06a` |

规则签清四条：

1. 数据包有效窗只覆盖 2026-12-05，其余日期不直接延长旧时窗，须重新确认输入和数据版本。
2. 降雨演示夹具日期 11-21 不在有效窗内，节点时间和营业状态按模拟处理，实测值缺失标为未知。
3. 公开出处不等于授权或当日可用；`confirmed_free`、`regular_reference` 不升级成当日事实。
4. 局部重排接分段复算时须换到同一有效窗下的路段与营业状态，不能拿 11-21 的演示值当事实导航。

## 7. 变更用例回归

`reproduction/week6/check_change_impact.py` 跑 11 个变更用例，失败项 0。

| 用例 | 说明 | 命中 | 复检 | 展开节点 |
| --- | --- | --- | --- | ---: |
| C01 | 室内替代通过整程复检 | `c02-n02` | feasible | 4 |
| C02 | 雨窗不与户外活动重叠 | 无 | 无 | 0 |
| C03 | 两个户外活动命中 | `c02-n02`、`c02-n03` | 无 | 0 |
| C04 | 缺少替代 | `c02-n02` | 无 | 0 |
| C05 | 替代不是室内 | `c02-n02` | 无 | 0 |
| C06 | 替代 ID 重复 | `c02-n02` | 无 | 0 |
| C07 | 替代费用超预算 | `c02-n02` | infeasible | 0 |
| C08 | 替代与其他节点冲突 | `c02-n02` | 无 | 0 |
| C09 | 替代时间格式不合法 | `c02-n02` | 无 | 0 |
| C10 | 来源不是模拟 | 无 | 无 | 0 |
| C11 | 事件类型不是降雨 | 无 | 无 | 0 |

C07 的整程复检给出 4 条 `R-BUD-01`，逐人费用 20000 分超过四人的 `8000/9000/10000/12000` 分上限，替代未通过，`updated` 为空。C10、C11 在事件入口抛 `ValueError`，不进入节点展开。C03 命中两个户外节点，没有可覆盖两者的固定室内替代，交人工调整。

交通反例另由 `reproduction/week6/check_transport_counterexamples.py` 覆盖：草稿 8 例、检测器 3 例，失败项 0。其中成员侧写 `bike`、节点侧写 `metro` 会报 4 条 `R-TRANS-01`，节点改 `bicycle` 后两侧归一消除违反。

## 8. 整程复检桥接

对 `fixtures/week5-route-demo.json` 的 r02 调 `recheck_route`，核对分段分钟、费用、来源、营业窗和尾差。

| 项 | 结果 |
| --- | --- |
| 状态 | feasible |
| 问题数 | 0 |
| 尾差 | `2401` → `601/600/600/600` 分，守恒 |
| 房间日期 | 2026-12-05 |
| 营业三态 | `[None, simulated, None, simulated, None]` |
| 时间线 | `t04a` / `poi-lanzhou-museum` / `t05a` / `poi-library-east` / `t06a` |
| r02 段序 | `t04a/t05a/t06a` |

`node-route-map.json` 的时间线与该序列一致，r02 段序一致。第五周复算的交通 `66` 分、活动 `105` 分、合计 `171` 分、16:21 返校、余量 39 分、逐人 400 分均沿用，不在本周重算。

## 9. 算法评测口径与当前值

| 指标 | 当前值 | 依据 |
| --- | --- | --- |
| 硬约束违反率 | 0/3 | 第四周三套候选的 `rule_result` 全 feasible |
| 变更用例回归 | 11/11，失败项 0 | `check_change_impact.py` |
| 交通反例回归 | 8 + 3，失败项 0 | `check_transport_counterexamples.py` |
| 节点映射回归 | 9 节点，失败项 0 | `build_node_route_map.py` |
| 整程复检 | feasible，0 问题 | `check_bridge` |
| 候选快照锚点 | 批次 `service-batch-aa68a680`、服务 `48a1b08c`、基线 `93a4b109` | `export_week4_candidates.py` |

评测只按固定输入与固定用例复跑，三态标注与可行性三态分开统计；软评分不参与硬过滤。开发集复测的 V3 输出 127/127、服务校验后 122/127、少的 5 条为预算字段被提交规则拦下并保留原分母，属既有口径，不记为本周新增验收。

## 10. 复跑命令

```
python -B reproduction/week6/export_week4_candidates.py
python -B reproduction/week6/build_node_route_map.py
python -B reproduction/week6/check_change_impact.py
python -B reproduction/week6/check_transport_counterexamples.py
python -B reproduction/week6/check_week6_recompute.py
python -B -m algorithm.check_route_recheck
python -B -m unittest discover -s tests -p "test_week6_reproduction.py"
```

从仓库根目录按上方顺序复跑，前五条会重新生成 `reproduction/week6/` 内的五份 JSON。先导出候选，再生成映射和依赖映射的变更结果。最后两条检查路线和生成物的一致性。若需保留手工改动，请在临时副本中运行。

前四份覆盖历史固定输入。第五份 `week6-recompute.json` 使用 12 月 5 日的执行版样例，复核雨情、路段顺序、预算阈值及延误时窗。闭馆替换及真实 HTTP 请求的延误处理另由 `python -B -m scripts.verify_week6_http` 演练。该演练使用合成身份和离线路线，真机结果单列。

## 11. 未覆盖与交接

- 独立数据复核、冻结后 10 条保留集验收仍待补，不记已验收。
- 真实票价、真实逐段耗时、当日开放与预约状态未核实，全部按模拟或未知处理。
- 真机复验、在线路线适配器、地图展示与两地提交不在 B 侧范围；A 待核服务输出与版本，C 待核地图展示。
- 第七周 `reports/week7-experiments.md` 承接实验与指标；第八周整理复现目录、图表和答辩材料。
