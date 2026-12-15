# 第五周向第六周交接

后端实现 `3e4bef4`，第五周 [PR #11](https://github.com/Ludywusy/tongxing-plan/pull/11) 基于第四周 [PR #10](https://github.com/Ludywusy/tongxing-plan/pull/10)。[接口契约](api-contract.md)第 2.12、2.13 节已接入。第 3 节的变更接口留待第六周实现。[验收报告](../reports/week5-acceptance.md)分别列出电脑端、模拟器和待复验项。

## 一套可重建的执行版

1. 在仓库根目录按[后端说明](week2-backend-run.md)启动服务。建议配置独立的 `TONGXING_ROOM_DB`。每轮用新的数据库文件或新房间，恢复测试只重启进程，保留同一路径和四份本机身份。不要删除团队共用库。
2. [四份合成表单](../fixtures/week5-room-input.json)使用北京时间 2026-12-05 13:30–17:00，房间四人均允许地铁、公交和步行。建房后依次加入，提交时省去 `member_id` 和 `display_name`。使用快照中的轮次和修订号发布，取得本轮新的 `candidate_batch_id`。
3. 四人投票后选定 `w2-66b4c876`，若首次选此案则为 v1。[HTTP 复跑脚本](../scripts/verify_week5_http.py)故意先选另一案并签满，再改选此案，所以[保存的执行快照](../reports/week5-service-evidence.json)是 v2。客户端以当前响应为准，不能写死版本或复用旧确认。
4. 四人各自确认当前版本。发起人用 `locked_plan` 原样请求 `POST /api/v0.1/rooms/{room_id}/start`。其他三人刷新，核对 `phase=executing`、`active_plan` 和 `started_at`。重启后核对同一批次、节点和版本。四机实测时先验证一台建房和读回，设备齐备后再填[真机记录](week5-four-device-test.md)。

## 各角色复验

| 负责人 | 可用输入 | 需要确认 |
| --- | --- | --- |
| B | [分段基准](../fixtures/week5-route-demo.json)和执行快照的 `active_plan.route.timeline` | 节点顺序为校门、兰州市博物馆、图书馆东区、校门。三条有向段为 t04a、t05a、t06a。复核每段有效时窗、费用、标签及预算条件 |
| C | [执行快照与报价响应](../reports/week5-service-evidence.json)、[接口契约](api-contract.md) | 地图示意降级、发起人启动、旧页恢复。日历与通知各自预览确认后再执行，取消不写入。旧批次缺分段时沿用原节点列表 |
| D | [采集方法](extraction-capture.md)、[模拟器摘要](../reports/week5-android-http.json)、[四机脚本](week5-four-device-test.md) | 采集原始投影和服务校验结果，单列真人、模拟、回放。独立核对三案、失败样例及设备证据 |
| A | [HTTP 复跑](../scripts/verify_week5_http.py)、[签收缺口](../reports/week5-acceptance.md) | 维护受限环境，核对 APK 版本和可用时段，汇总分岗复验结果 |

## 第六周联调起点

- 延误排练沿用本周独立输入。t05a 正常 14:48–15:08，返校 16:21，离最晚时间还剩 39 分钟。可分别模拟延误 10、39、40 分钟，检查等于截止时间和超 1 分钟的差异，仍需检查营业、其他偏好及整程限制。
- 降雨另用最后阶段任务包中的 `week6-demo-input.json`。甲预算 300 分时应识别超额 1700 分。甲本人改回 8000 分后才能选定水车博览园至中山桥的 `w2-3730d66a`。模拟降雨仅调整受影响首站和必要交通，保留中山桥。闭馆单开房间验证。第四周原输入的限制不变。
- 计划中的 `/changes/preview`、`/changes/cancel` 和 `/changes/apply` 需分别验证基线版本、预览归属、权限和持久化。预览不改生效版。取消不加版本，批准后只生成一次新版。旧版四人确认和新版发起人批准应分别可追溯。
