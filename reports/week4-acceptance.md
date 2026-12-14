# 第四周后端联调记录

2026-12-14，服务提交 [90e157a](https://github.com/Ludywusy/tongxing-plan/commit/90e157ab59c7bb860997460dded036cab4938420)。本机 FastAPI、SQLite 和四个独立 HTTP 身份已完成联调。第四周整体签收还需真实模型评测、D 的独立候选复核、对应 APK 和四台 Android 的操作记录。

## 可复跑的服务流程

使用 Python 3.13 安装 `backend/requirements.txt`。按[接口契约第 2.11 节](../docs/api-contract.md#211-自然语言抽取个人偏好草稿)设置 `TONGXING_EXTRACT_MODE=mock` 并启动服务。房间日期为 `2026-12-05`，时区为 `Asia/Shanghai`。抽取适配器只回放[合成样例](../schemas/preference-draft-cases.json)，提示版本为 `preference-extract-v1`。

1. 一人建房，三人分别加入。按 m01 至 m04 顺序调用 `POST /rooms/{room_id}/preferences/me/extract`，分别传 C07、C02、C03、C06 的 `source_text`。第一条完整，后三条返回追问。每次抽取前后的本人房间快照完全一致。
2. 模拟用户核对和补答后，将[固定四人输入](../fixtures/week4-benchmark-input.json)中本人完整表单提交到 `PUT /rooms/{room_id}/preferences/me`。排除 `member_id` 和 `display_name`。四次保存使修订号从 0 增至 4，分别重发同样表单时修订号和人数均保持原值。
3. 发起人用 `collection_round=1`、`preference_revision=4` 发布候选。四人分别投中山桥，发起人选定后四人确认同一版本。用同一 SQLite 文件重启，四个身份都读到了 `w2-93d032f1 / v1` 和 4/4 的确认进度。

[本次 HTTP 返回的三套候选、节点、费用和锁定结果](week4-service-candidates.json)记录批次 `b-3f991832194e44dbb60cbaa02a86e9f2`。每次新建房间发布时服务会生成新的批次号。[离线规划基准](week4-planning-benchmark.md)的批次号由固定输入派生。复核时比较候选 ID、规则指纹和费用。

| 候选 | 北京时间 | 每人费用 | 四人合计 | 规则指纹 |
| --- | --- | ---: | ---: | --- |
| 中山桥 · `w2-93d032f1` | 13:30–14:53 | 11 元 | 44 元 | `76b0afba` |
| 小西湖公园 · `w2-8a15b113` | 13:30–15:09 | 14 元 | 56 元 | `fdce4375` |
| 兰州市博物馆 · `w2-6f5ed2b9` | 13:30–15:08 | 4 元 | 16 元 | `df984ab0` |

三套候选的服务端规则结果均为 `feasible`，触发硬约束的候选为 0/3。规划器为 `planner-baseline-0.1`，数据为 `lzu-poi-1.0.0`，交通、费用和营业时窗均为模拟数据，适用时间为当日 13:30–17:00。

## 回归和待验项

在仓库根目录激活虚拟环境后运行。

```powershell
python -m unittest discover -s tests -p 'test_*.py'
python -m unittest discover -s algorithm -p 'test_*.py'
python schemas/check_preference_draft.py
python -m algorithm.check_draft_validator
python -m scripts.evaluate_week4_extraction
python -m algorithm.check_route_recheck
```

后端等 70 项和算法 7 项均通过。抽取接口新增 11 项，覆盖权限、空白和长度上限、上游异常、无效结构、房间日期、旧轮次、手填重试、四人发布和重启。Schema 检查通过 7 个草稿和 8 个非法输入。固定其他条件后，个人上限 80 元时花费 80 元通过，81 元只触发 `R-BUD-01`。

- A 提供真实模型版本和受限联调环境。当前已测试模型请求格式、超时、限流和无效响应，真实模型准确率待测。
- B 确认中文地点标签映射，D 按[评测口径](week4-extraction-evaluation.md)分别核对原始输出和规则校验结果。40 条样例目前完成结构校验，开发集 30 条，保留集 10 条。D 独立复核三套候选的分段、营业时窗和分摊。
- C 核对表单定位并提供 APK 的提交号与 SHA-256，C/D 按[四机脚本](../docs/week4-four-device-test.md)执行。四台 Android 的实测结果待补。
