# 第四周联调与第五周交接

后端基线为 [90e157a](https://github.com/Ludywusy/tongxing-plan/commit/90e157ab59c7bb860997460dded036cab4938420)。[联调记录](../reports/week4-acceptance.md)列出启动方式、复跑步骤与待验项。

## C 端填报

- 客户端按[接口契约第 2.11 节](api-contract.md#211-自然语言抽取个人偏好草稿)发送本人文本。用 `context` 核对房间、成员、收集轮次，并核对本机编辑轮次。旧响应不得覆盖新输入。
- 以 `fields.*.state` 区分明确、缺项、含糊和冲突。用 `draft` 初始化可编辑表单，`issues[].field` 定位控件。C03 的 `/fields/available_windows/value/0/end` 定位第一段结束时间。C02 的 `/fields/budget_cap` 需要同时确认人均和往返交通口径。
- 503 保留文字供重试或手填，409 刷新快照并核对轮次。用户确认后再保存完整表单。预算传整数分，80 元传 8000。当前 `mock` 仅支持七条契约样例，四机脚本的 D04 系列需另接模型。

## B、D 复核

[字段定义](../schemas/preference-draft.schema.json)维护四态、类型和原因码，[响应定义](../schemas/preference-draft-response.schema.json)引用这些定义。B 需确认地点类型映射，D 的 `exact` 按 `resolved` 对应。评测时按原因码把预算口径问题映射到 `budget_basis`，按时间窗路径把子项问题映射到 `available_windows`。

真实模型评测使用独立测试进程和合成样例。针对同一输入，分别取 `ExtractionProvider.extract` 的返回值与 `backend.extraction.checked_fields` 的结果。前者保留模型提供的字段和原始问题，后者重新执行服务端规则。两阶段按[评分脚本输入格式](../reports/week4-extraction-evaluation.md)投影五个必填字段和追问集合。只对明确字段取规范值，预算口径投影只留 `scope`、`includes_transport`。失败仍记入分母。采集文件按样例 ID 关联，仅保留脱敏字段、问题类别、耗时和版本。原文、令牌和房间凭证留在测试环境。

## 第五周可复用的计划

[候选与锁定快照](../reports/week4-service-candidates.json)提供三套模拟线路。用 `locked_plan.candidate_id` 匹配 `candidates[]`，用 `locked_plan.version` 识别确认版本。按 `nodes[]` 的顺序读取 `node_id`、`kind`、起止时间、交通方式和 `source`。完整路线费用取 `cost_per_member` 和 `team_cost`，逐段复算另见[第五周演示路线](../fixtures/week5-route-demo.json)。

本次锁定版本为中山桥 `w2-93d032f1 / v1`，代表四人已确认。服务端仍处于 `confirming`。开始行程、地图、日历导出和通知复制需在第五周接入。模拟交通只覆盖北京时间 2026-12-05 13:30–17:00。
