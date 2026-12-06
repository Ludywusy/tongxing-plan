# 第三周规划与投票报告（B 岗算法证据）

> 生成器版本 `week3-report-0.1`，报告指纹 `0642578a`。除第 11 节耗时外，全部内容可由命令复现。

## 1. 版本与环境

| 项 | 值 |
| --- | --- |
| Python | 3.13.14 |
| 规划器版本 | planner-baseline-0.1 |
| 评分口径 | group-score-0.1 |
| 决策算法版本 | decision-draft-0.1 |
| 回归版本 | week3-regression-0.1 |
| 对齐契约版本 | api-contract-v0.1 |
| 报告生成器版本 | week3-report-0.1 |
| 固定样例版本 | 1.1 |
| 数据版本 | draft-mock-0.1 |
| 数据性质 | 模拟数据 is_mock=true |

## 2. 复跑命令

```powershell
python -m unittest discover -s algorithm -p "test_*.py"
python -m algorithm.planner_baseline
python -m algorithm.decision
python -m algorithm.week3_regression
python -m algorithm.week3_regression --json
python -m algorithm.week3_report
```

第一周算法测试：执行 9 项，失败 0，错误 0。

## 3. 十二场景回归结果

- 通过 12 / 12，失败 0
- 回归指纹 `711c2645`

| 编号 | 验证重点 | 预期 | 结果 | 关键证据 |
| --- | --- | --- | --- | --- |
| SC-01 | 正常四人、三条以上可行路线 | 三条以上不同可行候选，逐人费用与排序理由可核查 | 通过 | 可行候选 16 条；候选编号互不重复 |
| SC-02 | 共同窗不存在或返校时间不足 | 实际无解，指出正确成员或节点 | 通过 | 共同窗为空时不枚举候选；共同窗为空时无可行候选 |
| SC-03 | 预算等号与超一分 | 临界通过，超一分报出成员与数值，原输入保留 | 通过 | 等于上限通过；超一分被拒绝 |
| SC-04 | 禁忌或交通冲突 | 相关候选被过滤，别名与正式码一致 | 通过 | 不接受 metro 时命中交通规则；交通冲突候选全部被过滤 |
| SC-05 | 缺返程、营业或价格未知 | 补项而不虚构数据，结果可解释 | 通过 | 营业未知：前置校验码 opening_unknown；营业未知：受影响路线不判可行 |
| SC-06 | 无兴趣与明显偏好差异 | 中性 0.5、四人等权和分项一致 | 通过 | 无兴趣样例仍产生可行候选；四人均标记中性 |
| SC-07 | 候选评分同分、输入顺序改变 | 并列结果确定，重复运行一致 | 通过 | 两条候选精确分数相同；同分按候选编号升序 |
| SC-08 | 同一成员重试投票与改投 | 总投票人数不超四，当前票替换 | 通过 | 三次提交均通过；当前票只有 1 张 |
| SC-09 | 票数并列 | 已公布群体分再按编号得到相同推荐 | 通过 | 票数二比二并列；同票按已公布群体分取推荐 |
| SC-10 | 改预算并 reopen 重规划 | 旧批票与选择拒绝，新批按最新四份输入生成 | 通过 | 两次选定均通过；首次选定为 v1 |
| SC-11 | 规划晚到与旧版本确认 | 输入修订不符的结果作废，旧确认不锁新版本 | 通过 | 同版本的规划结果接收；三类晚到结果都映射到 STALE_PLANNING_INPUT |
| SC-12 | 全部失败或只有少量可行候选 | 输出实际条数与原因，票不会把不可行变可行 | 通过 | 枚举上限为一时只产生一条；不复制路线凑数 |


## 4. 候选样例与契约投影

### 4.1 发布批次字段

| 字段 | 取值 |
| --- | --- |
| candidate_batch_id | w3-batch-1119e8e4 |
| preference_revision | 1 |
| input_hash | e54162d6 |
| dataset_version | draft-mock-0.1 |
| planner_version | planner-baseline-0.1 |
| collection_round | 1 |
| feasible_count | 16 |
| summary_message | 可行 16 条。 |

候选总数 16。

### 4.2 前三候选

| 候选 | 时间窗 | 耗时 | 团队总费用(元) | 群体分 | 最低分 | 满足 | 牺牲 | 标记 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| w2-2d874015 | 13:30–16:15 | 165 分钟 | 108.00 | 0.750000 | 0.000000 | m01,m02,m03 | m04:craft | 费用/营业/交通为模拟数据 |
| w2-c10b6a00 | 13:30–16:15 | 165 分钟 | 108.00 | 0.750000 | 0.000000 | m01,m02,m03 | m04:craft | 费用/营业/交通为模拟数据 |
| w2-17870041 | 13:30–16:15 | 165 分钟 | 120.00 | 0.750000 | 0.000000 | m01,m02,m03 | m04:craft | 费用/营业/交通为模拟数据 |

### 4.3 契约候选样例（w2-2d874015）

```json
{
  "candidate_id": "w2-2d874015",
  "display_name": "p-park > p-gallery",
  "window": {
    "start": "2026-11-21T13:30:00+08:00",
    "end": "2026-11-21T16:15:00+08:00"
  },
  "cost_per_member": {
    "m01": 2700,
    "m02": 2700,
    "m03": 2700,
    "m04": 2700
  },
  "nodes": [
    {
      "node_id": "w2-2d874015-n01",
      "start": "2026-11-21T13:30:00+08:00",
      "end": "2026-11-21T13:45:00+08:00",
      "kind": "transit",
      "transport": "metro"
    },
    {
      "node_id": "w2-2d874015-n02",
      "start": "2026-11-21T13:45:00+08:00",
      "end": "2026-11-21T14:45:00+08:00",
      "kind": "activity",
      "place_tag": "outdoor",
      "indoor": false
    },
    {
      "node_id": "w2-2d874015-n03",
      "start": "2026-11-21T14:45:00+08:00",
      "end": "2026-11-21T15:00:00+08:00",
      "kind": "transit",
      "transport": "metro"
    },
    {
      "node_id": "w2-2d874015-n04",
      "start": "2026-11-21T15:00:00+08:00",
      "end": "2026-11-21T16:00:00+08:00",
      "kind": "activity",
      "place_tag": "exhibition",
      "indoor": true
    },
    {
      "node_id": "w2-2d874015-n05",
      "start": "2026-11-21T16:00:00+08:00",
      "end": "2026-11-21T16:15:00+08:00",
      "kind": "transit",
      "transport": "metro"
    }
  ],
  "team_cost": 10800,
  "score": {
    "group_score": 0.75,
    "min_member_score": 0.0,
    "members": {
      "m01": {
        "coverage": 1.0,
        "matched_tags": [
          "photo"
        ],
        "unmatched_tags": [],
        "used_neutral_score": false
      },
      "m02": {
        "coverage": 1.0,
        "matched_tags": [
          "outdoor"
        ],
        "unmatched_tags": [],
        "used_neutral_score": false
      },
      "m03": {
        "coverage": 1.0,
        "matched_tags": [
          "exhibition"
        ],
        "unmatched_tags": [],
        "used_neutral_score": false
      },
      "m04": {
        "coverage": 0.0,
        "matched_tags": [],
        "unmatched_tags": [
          "craft"
        ],
        "used_neutral_score": false
      }
    }
  },
  "source": {
    "type": "simulated",
    "note": "费用与营业取自候选枚举所用数据版本，许可未确认时留空。",
    "retrieved_at": null,
    "license": null,
    "is_mock": true
  },
  "rule_result": {
    "candidate_id": "w2-2d874015",
    "fixture_version": "1.1",
    "input_fingerprint": "74c372c5",
    "status": "feasible",
    "reasons": [],
    "missing_fields": []
  }
}
```


## 5. 逐人评分（w2-2d874015）

| 成员 | 覆盖分 | 命中标签 | 未命中标签 | 未填兴趣 |
| --- | --- | --- | --- | --- |
| m01 | 1.000000 | photo | 无 | 否 |
| m02 | 1.000000 | outdoor | 无 | 否 |
| m03 | 1.000000 | exhibition | 无 | 否 |
| m04 | 0.000000 | 无 | craft | 否 |

评分备注：

- 覆盖分为 interest_weight 与候选标签的代理值，不等于真实满意度。
- 权重口径与 POI 字段清单未回签，取 fixture.interest_weight 现算。
- 金额为整数分，未做元/分换算与按组分摊。


## 6. 投票、推荐与选定（正常链路）

### 6.1 输入

| 成员 | 所投候选 |
| --- | --- |
| m01 | w2-2d874015 |
| m02 | w2-2d874015 |
| m03 | w2-c10b6a00 |
| m04 | w2-c10b6a00 |
批次 `w3-batch-1119e8e4`，偏好修订 r1，投票受理结果：ok, ok, ok, ok。

### 6.2 计票与推荐

| 名次 | 候选 | 票数 | 已公布群体分 | 说明 |
| --- | --- | --- | --- | --- |
| 1 | w2-2d874015 | 2 | 0.750000 | 票数 2；同票按已公布群体分 3/4 降序，再按候选编号升序。 |
| 2 | w2-c10b6a00 | 2 | 0.750000 | 票数 2；同票按已公布群体分 3/4 降序，再按候选编号升序。 |
| 3 | w2-17870041 | 0 | 0.750000 | 票数 0；同票按已公布群体分 3/4 降序，再按候选编号升序。 |
| 4 | w2-24f445ff | 0 | 0.750000 | 票数 0；同票按已公布群体分 3/4 降序，再按候选编号升序。 |
| 5 | w2-37c600f2 | 0 | 0.750000 | 票数 0；同票按已公布群体分 3/4 降序，再按候选编号升序。 |
其余 11 条候选均为 0 票，完整排序见 JSON 出口。

- 推荐候选 `w2-2d874015`，实际选定 `w2-2d874015`，是否偏离推荐：否
- 产生计划版本 `v1`，投票锁定：是
- 决策指纹 `dedc6fd4`

### 6.3 四人同版本确认

| 成员 | 确认结果 |
| --- | --- |
| m01 | ok |
| m02 | ok |
| m03 | ok |
| m04 | ok |
锁定状态：已锁定。


## 7. 改预算后旧票被拒（失效链路）

### 7.1 操作序列

1. 发起人对房间执行 reopen，偏好修订推进到 r2
2. m04 预算由 12000 收紧为 2800 分
3. 用新输入重新发布批次 `w3-batch-3735d66b`

### 7.2 批次字段对照

| 字段 | 旧批次 | 新批次 |
| --- | --- | --- |
| candidate_batch_id | w3-batch-1119e8e4 | w3-batch-3735d66b |
| preference_revision | r1 | r2 |
| input_hash | e54162d6 | 3eaaf719 |
| dataset_version | draft-mock-0.1 | draft-mock-0.1 |
| 可行候选数 | 16 | 8 |

数据版本未变、批次标识与输入指纹均已变化，符合五字段相互独立的约定。

### 7.3 被拒请求

| 请求 | 算法错误码 | 契约错误码 |
| --- | --- | --- |
| 对旧批次候选投票 | stale_candidate_batch | `STALE_CANDIDATE_BATCH` |
| 用旧计划版本确认 | stale_plan_version | `STALE_PLAN_VERSION` |

### 7.4 新批次计票与选定

- 新批次四人改投可行候选 `w2-a9053fe5`，实际选定 `w2-a9053fe5`
- 新计划版本 `v2`，与旧版本 `v1` 不复用



## 8. 失效规则与错误码映射

| 算法错误码 | 契约错误码 | 触发场景 |
| --- | --- | --- |
| unknown_member | `FORBIDDEN` | 未在房间登记的四人名单内投票 |
| stale_candidate_batch | `STALE_CANDIDATE_BATCH` | 请求指向已失效的旧候选批次 |
| candidate_not_in_batch | `CANDIDATE_NOT_FOUND` | 所投候选不在当前批次列表内 |
| candidate_not_feasible | `CANDIDATE_NOT_FEASIBLE` | 对缺项或非可行候选投票或选定 |
| votes_frozen | `INVALID_PHASE` | 选定后投票已锁定仍发起改投 |
| stale_preference_revision | `STALE_PLANNING_INPUT` | 晚到结果携带的偏好修订不是当前值 |
| stale_dataset_version | `STALE_PLANNING_INPUT` | 晚到结果携带的数据版本不是当前值 |
| stale_input_hash | `STALE_PLANNING_INPUT` | 晚到结果对应的完整输入已被改动 |
| stale_plan_version | `STALE_PLAN_VERSION` | 确认请求的计划版本已被新版本取代 |
| votes_incomplete | `VOTES_PENDING` | 四人未全部投出当前票就要求推荐选定 |


## 9. 数据包核对

- 数据包版本 ['lzu-poi-1.0.0']；POI 12 个，室内 6、室外 6，闭馆不入候选 ['poi-dunhuang-art']。
- 有向段 34 条，事实层耗时未知 34 条、票价未知 18 条。
- 按组分摊段 2 条，复算分摊 [{'m01': 601, 'm02': 600, 'm03': 600, 'm04': 600}, {'m01': 650, 'm02': 650, 'm03': 650, 'm04': 650}]。
- 演示路线 r01 段数=3 闭合=True 终点=campus-lzu-chengguan-west；r02 段数=3 闭合=True 终点=campus-lzu-chengguan-west；r03 段数=3 闭合=True 终点=campus-lzu-chengguan-west；r04 段数=3 闭合=True 终点=campus-lzu-chengguan-west。
- 适配后地点 11 个、可用边 32 条；按地点排列枚举 24 条，可行 6 条，缺项 17 条。
- 适配数据版本 lzu-poi-1.0.0，模拟标记 True，演示时窗 {'valid_from': '2026-12-05T13:30:00+08:00', 'valid_until': '2026-12-05T17:00:00+08:00'}。


## 10. 覆盖边界与待办

1. 纯计算回归不覆盖服务端权限、阶段与持久化，由集成测试验证。
2. 检测器六字段与整体规划输入指纹分别计算，投影不互相替换。
3. 对外分数保留六位小数；内部排序仍按精确分数，差异需与页面同步。
4. 原始基线指纹的已评分列表按枚举顺序写入，建议按候选编号排序后取指纹。
5. 契约新增 planner_version 与 collection_round，发布请求需一并携带。
6. 决策草稿错误码经映射转成契约 code，服务端错误结构未改。
7. 数据包事实层耗时与费用均为 unknown，只有演示层可枚举，须标 is_mock。
8. group_total 交通段需逐人分摊，当前规划器按每人同额记账，暂不接入。
9. 演示层交通时窗只覆盖 2026-12-05，固定样例日期为 2026-11-21。
10. 演示路线按段 ID 展开，当前枚举器按地点排列生成，两者口径不同。
11. 部分候选缺项而可行数足够时 shortage 不汇总缺项，证据只在逐条 precheck。
12. 数据包版本 ['lzu-poi-1.0.0']；POI 12 个，室内 6、室外 6，闭馆不入候选 ['poi-dunhuang-art']。
13. 有向段 34 条，事实层耗时未知 34 条、票价未知 18 条。
14. 按组分摊段 2 条，复算分摊 [{'m01': 601, 'm02': 600, 'm03': 600, 'm04': 600}, {'m01': 650, 'm02': 650, 'm03': 650, 'm04': 650}]。
15. 演示路线 r01 段数=3 闭合=True 终点=campus-lzu-chengguan-west；r02 段数=3 闭合=True 终点=campus-lzu-chengguan-west；r03 段数=3 闭合=True 终点=campus-lzu-chengguan-west；r04 段数=3 闭合=True 终点=campus-lzu-chengguan-west。
16. 适配后地点 11 个、可用边 32 条；按地点排列枚举 24 条，可行 6 条，缺项 17 条。
17. 适配数据版本 lzu-poi-1.0.0，模拟标记 True，演示时窗 {'valid_from': '2026-12-05T13:30:00+08:00', 'valid_until': '2026-12-05T17:00:00+08:00'}。


## 11. 耗时（参考值，不入指纹）

- 第一周算法测试 16 ms
- 十二场景回归 53 ms
- 单次完整规划 2 ms
- 报告装配 5 ms

生成总耗时约 88 ms。

