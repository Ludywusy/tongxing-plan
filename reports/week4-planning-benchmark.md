# 第四周规划基准报告（B 岗算法证据）

> 同一固定输入生成三套不同可行候选，逐人费用与硬约束复检可复现。数据为模拟，费用与营业不是实价或当日承诺。

## 1. 版本与环境

| 项 | 值 |
| --- | --- |
| Python | 3.13.14 |
| 规划器版本 | planner-baseline-0.1 |
| 服务入口版本 | planner-service-0.1 |
| 数据版本 | lzu-poi-1.0.0 |
| 数据性质 | 模拟 `is_mock=true`，`status=simulated` |
| 场景日期 | 2026-12-05（数据仅支持该日 13:30–17:00） |
| 时区 | Asia/Shanghai（`+08:00`） |
| 评分口径 | group-score-0.1 |

## 2. 固定输入

输入文件 `fixtures/week4-benchmark-input.json`，由 `fixtures/demo-trip.json` 派生：房间日期与四人可用窗从 11-21 对齐到 12-05，去掉 1.1 的候选与雨天事件，保留房间日期、时区、出发点和四份已确认偏好。

| 成员 | 可用窗 | 预算上限 | 交通 | 禁忌 | 兴趣 |
| --- | --- | --- | --- | --- | --- |
| m01 | 13:00–17:30 | 8000 分 | metro / walk | 无 | photo(3) |
| m02 | 13:30–18:00 | 9000 分 | metro / walk | 无 | outdoor(2) |
| m03 | 13:00–17:00 | 10000 分 | metro / walk | 无 | exhibition(3) |
| m04 | 13:30–17:30 | 12000 分 | metro / walk | 无 | craft(2) |

四人均声明 `budget_basis={includes_transport:true, scope:per_person, share_rule:null}`；共同可用窗为 13:30–17:00，覆盖数据模拟窗。

## 3. 复跑命令

```powershell
python -c "import json; from algorithm.planner_service import build_service_result as b; r=b(json.load(open('fixtures/week4-benchmark-input.json',encoding='utf-8')),data_root='.'); print(r['candidate_batch']['candidate_batch_id'],r['service_fingerprint'],r['baseline_fingerprint'])"
```

## 4. 批次元数据

| 项 | 值 |
| --- | --- |
| 候选批次 ID | `service-batch-aa68a680` |
| 偏好修订 | 1 |
| 输入哈希 | `88c1a164` |
| 数据版本 | `lzu-poi-1.0.0` |
| 服务指纹 | `48a1b08c` |
| 基线指纹 | `93a4b109` |
| 可行候选数 | 3 |
| 候选不足说明 | 无（shortage 为空） |
| 候选 ID | w2-93d032f1 / w2-8a15b113 / w2-6f5ed2b9 |

同一输入连跑两次，服务指纹与三个候选 ID 完全一致，排序稳定。

## 5. 三套候选

| 候选 | 地点 | 全程窗 | 停留 | 逐人费用 | 团队合计 |
| --- | --- | --- | --- | --- | --- |
| w2-93d032f1 | 中山桥（landmark，室外） | 13:30–14:53 | 13:58–14:23 | 各 1100 分 | 4400 分 |
| w2-8a15b113 | 小西湖公园（park，室外） | 13:30–15:09 | 14:01–14:36 | 各 1400 分 | 5600 分 |
| w2-6f5ed2b9 | 兰州市博物馆（museum，室内） | 13:30–15:08 | 13:48–14:48 | 各 400 分 | 1600 分 |

三套路线结构相同（去程地铁 → 单一活动 → 返程地铁），差异在目的地：室外地标、室外公园、室内博物馆。逐人费用按成员 ID 字典序分摊后四人均等，团队合计为四人总和。

费用与营业数据：`source.type=simulated`、`source.is_mock=true`、检索日 2026-12-01、`license=null`。中山桥与小西湖公园演示窗 08:00–18:00，兰州市博物馆 09:00–17:00、入馆截止 16:30；三个活动停留均落在对应演示窗内。费用是模拟预留，不是实价。

## 6. 硬约束复检

对每个候选调用检测器复核去程、活动、衔接与返程：

| 候选 | rule status | reasons | missing_fields |
| --- | --- | --- | --- |
| w2-93d032f1 | feasible | 0 | 0 |
| w2-8a15b113 | feasible | 0 | 0 |
| w2-6f5ed2b9 | feasible | 0 | 0 |

触发至少一项硬约束的候选数 **0/3**，满足基准要求。每条 `rule_result` 保留完整 `input_fingerprint`（分别为 `76b0afba`、`fdce4375`、`df984ab0`），未被整体规划哈希替换。

## 7. 软评分与取舍

| 候选 | 群体分 | 最低成员分 | 命中 | 未命中 |
| --- | --- | --- | --- | --- |
| w2-93d032f1 | 0.25 | 0.0 | m02: outdoor | 无 |
| w2-8a15b113 | 0.25 | 0.0 | m02: outdoor | 无 |
| w2-6f5ed2b9 | 0.0 | 0.0 | 无 | m02: outdoor |

群体分与最低成员分只用于稳定排序，不参与硬过滤。三套的主要区分来自目的地类别和费用，软分仅 m02 的 outdoor 在前两套命中；最低成员分全为 0，说明没有一套让四人都命中兴趣。兴趣未命中的成员不因此被淘汰。

## 8. 未覆盖与交接

- 本基准只用 `lzu-poi-1.0.0` 的 12-05 模拟窗；其余日期、真实票价、真实逐段耗时与开放状态不在本包范围。
- 候选费用与营业均为模拟值，未取得再利用许可，不用于实价承诺或地图导航。
- 缺共同时间、缺交通边、数据超适用窗的无解场景未纳入本三候选基准，另按回归场景单独记录。
- 第五周所需分段耗时、节点 ID、交通方向与来源字段随候选 `nodes[].source` 一并提供。
