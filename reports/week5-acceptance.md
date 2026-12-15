# 第五周联调记录 · 后端与设备

2026-12-15（北京时间）更新。路线、启动和导出的后端实现见 [3e4bef4](https://github.com/Ludywusy/tongxing-plan/commit/3e4bef44473db432ac755d07bde1b80cb46e498f)。服务端验收用例通过，真实模型已完成三轮开发集评测。四台 Android 真机仍为 **0/4**，C 的匹配 APK 和时段待确认。队内验收尚未完成。

## 复跑结果

所有演示房间均为合成输入，业务时区为 Asia/Shanghai。交通使用 `lzu-poi-1.0.0` 的 2026-12-05 13:30–17:00 模拟窗。服务真实启动时间和演示出行时间分别记录。

| 范围 | 实际结果 | 可复验证据 |
| --- | --- | --- |
| Python 回归 | 后端等 106 项、算法 7 项通过。新增明确枚举、歧义与冲突、禁忌原因码和原始投影别名测试 | [测试代码](../tests) |
| 真实模型开发集 | V3 30/30 条有效。服务校验后明确字段命中 122/127，应追问覆盖 23/23，额外追问 0 次，无依据填值 0/23 | [V3 结果与候选版本](week5-extraction-v3.md) · [历史结果](week5-extraction-evaluation.md) |
| 数据与规则 | 7 份草稿通过、8 份非法输入被拦截。路线复检、POI 数据和个人预算边界通过。40 份抽取输入已通过结构检查 | [采集与评分说明](../docs/extraction-capture.md) |
| HTTP 服务 | 两个独立 Uvicorn 进程先后打开同一临时 SQLite。四人确认 v1，改选 v2 后重新确认 4/4，启动后重启，四个成员均读回相同 v2 | [脱敏执行快照与路线响应](week5-service-evidence.json) |
| Android 网络 | 单台 Android 35 模拟器，America/Los_Angeles，使用 Android 的 HttpURLConnection 发送 48 次请求，四个身份均可恢复。通知 SHA-256 与电脑复跑一致 | [模拟器摘要](week5-android-http.json) |
| 路线与金额 | 市博至图书馆线，交通 66 分钟、活动 105 分钟，共 171 分钟，16:21 返校。每人 400 分，四人 1600 分。另一条组费 2401 分按 601、600、600、600 分复验 | [D 的 r02 期望](../fixtures/week5-route-demo.json) |
| 来源与回退 | 在线结构用受控响应验证。实际 HTTP 进程注入超时，有覆盖时回退到 t04a，同方向改公交无覆盖时返回空路段。模拟值和未知实测值分开 | [路段测试](../tests/test_route_lookup.py) |
| 权限与并发 | 普通成员启动返回 403，旧预览与未完成确认返回 409。四个并发启动只留 1 条开始记录，改选与启动争用时仅有一个写入成功。旧库可恢复原节点 | [执行态测试](../tests/test_trip_execution.py) |
| 导出与取消 | 预览、确认前后数据库无变化。拒绝跨人、跨用途、未确认和旧版本。另用 Python icalendar 6.3.2 解析实际响应，得到 1 个事件，中文和转义保留，UTC 05:30–08:21 对应北京时间 13:30–16:21 | [导出测试](../tests/test_plan_exports.py) |

模拟器首次调试时，Windows 拒绝绑定默认端口。改用空闲的模拟器控制和 ADB 端口后连通。强制每次关闭连接时观察到响应提前结束。改为 Android 默认连接复用后，两轮完整流程均通过。C 端仍需复测真实网络下的大快照、重试与中断恢复，尚不能据此认定 Flutter 客户端已通过。

## 操作步骤

在安装了 `backend/requirements.txt` 的 Python 3.13 环境中，从仓库根目录运行。HTTP 复跑自动使用临时库及回环地址，进程退出后清理。不会调用真实模型或真实地图服务。

```powershell
python -m unittest discover -s tests -p "test_*.py"
python -m unittest discover -s algorithm -p "test_*.py"
python schemas/check_preference_draft.py
python -m algorithm.check_draft_validator
python -m scripts.evaluate_week4_extraction
python -m scripts.validate_poi_data --demo
python -m algorithm.check_route_recheck
python -m scripts.verify_week5_http
```

模拟器额外需要 JDK、Android SDK command-line tools 的 d8 和平台工具 adb。设置 JAVA_HOME 和 ANDROID_HOME。先启动一台可访问宿主机回环网关的专用 Android 模拟器，系统版本 API 26 及以上。将示例编号换成 `adb devices` 列出的模拟器。脚本只向指定模拟器传入临时测试程序，运行后移除，不安装应用。

```powershell
adb devices
python -m scripts.verify_week5_android --emulator emulator-5554
```

## 签收缺口

- A 已完成 V3 开发集复测。B 复核交通枚举和未知禁忌边界，D 核对计分与版本。各方回签并冻结后，D 独立验收 10 条保留集。
- B、D 独立复核候选时刻、分摊与标签口径。未调用真实地图服务，不可将模拟路线用作当日导航。
- C 提供 APK 源码提交、版本、SHA-256 和设备时段。C、D 按[四机脚本](../docs/week5-four-device-test.md)复验。需记录真实日历导入、通知粘贴、取消无文件及剪贴板写入和非上海时区设备结果。
- A 在[联调记录 #8](https://github.com/Ludywusy/tongxing-plan/issues/8)协调材料与时间。实际地址、未脱敏记录和凭证仅通过受限渠道交换。
