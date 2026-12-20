# 抽取评测采集

**已完成的冻结批次。** D 已在 `f063d10` 使用规则 `9fef266e8b0dbd53` 完成 [10 条保留集独立评测](../reports/week5-extraction-holdout.md)。正文中的保留集采集步骤用于追溯原流程。当前开发版已更改交通证据校验，原始投影、提示和计分脚本未变。新增回归仅使用另造的草稿与模拟上游。冻结批次的 41/43 保持原值，开发版真实模型表现待另测。

只使用 [D 的合成输入](../fixtures/week4-extraction-cases.json)。默认命令检查变量是否存在、数据及规则版本，不输出值，不请求模型。环境变量设在执行命令的进程中，修改 Windows 用户变量后请从新终端运行。

| 环境变量 | 含义 |
| --- | --- |
| `TONGXING_EXTRACT_MODE` | 真实采集用 `model`。回放模式无法产生真实成绩 |
| `TONGXING_EXTRACT_MODEL` | 受限服务中的模型版本名 |
| `TONGXING_EXTRACT_URL` | 完整的兼容 Chat Completions 请求地址，远程使用 HTTPS |
| `TONGXING_EXTRACT_API_KEY` | 需要鉴权时在本机配置，请勿放入命令参数、代码或公开记录 |

在仓库根目录激活后端虚拟环境。先检查配置，确认所选服务允许处理团队合成样例后，按需逐条运行。

```powershell
python -m scripts.capture_extraction
python -m scripts.capture_extraction --run --split development --limit 1
python -m scripts.capture_extraction --run --split development
```

连通性测试单独存档。开发集为 30 条，模型、规则、标签映射和提示版本冻结后，D 再独立运行 `python -m scripts.capture_extraction --run --split holdout` 验收 10 条保留集。不要基于保留集调参。只用正式批次评分，不拼接不同轮次的成功结果。

每次运行在已被 Git 忽略的 `tmp/extraction/<run_id>/` 生成两份投影及各自的 `-score.json`。核对运行编号、样例 ID、数据版本、模型、提示摘要、规则指纹及实际分母。使用 [D 的离线评分口径](../reports/week4-extraction-evaluation.md) 复核。数据留在受限渠道。

- `model_raw.json` 记录通过草稿结构检查的模型投影和原始追问字段。每条样例只发起一次模型请求。
- `service_validated.json` 使用该次回复执行 `checked_fields`。模型耗时与含服务校验的总耗时分别记录。结构、上游或超时失败仍记入尝试次数。
- 只投影明确的五个必填字段。保留明确无禁忌的空列表，未知词用占位符表示。预算口径只记范围和交通标志。追问按字段去重，预算范围问题归入 `budget_basis`，时间子路径归入 `available_windows`。
- 对 `invalid_response`，新版采集器附上 `failure_stage`。依次区分模型输出解析（`provider_output`）、草稿结构（`draft_schema`）、模型投影（`raw_projection`）、服务校验（`service_validation`）和校验结果投影（`service_projection`）。上游已失败时，下游保留同一失败位置。草稿结构失败时只记首个错误的预定义区域 `section` 和校验关键字 `schema_rule`，不保存动态属性名、错误消息或值。旧批次缺少这些字段，不能据此推断失败原因。
- 对 `upstream_error`，采集器保留 HTTP 状态码 `http_status` 或受控的类别 `upstream_category`，例如连接、代理或证书校验失败。不会把上游的状态码和内部分类转发给房间成员。旧记录只有 `upstream_error` 时，无法判断具体原因。
- 收到 HTTP 401、402、403、404、407 或 429 时，先保存这次失败再停止后续请求。命令输出中 `planned` 为计划数，`attempted` 为已尝试数。提前停止时命令以非零状态退出，保留两阶段的部分评分用于排错。评分文件的 `not_run` 按整个指定集合计算。排障后独立复跑完整批次。
- 采集不读房间令牌，不记录输入正文、原始回复、问题话术或凭证。合成测试验证工具行为，只有实际调用的独立批次可以报告真实模型指标。

## A 侧对 [D 的复核意见](https://github.com/Ludywusy/tongxing-plan/pull/12) 的处理

**采集口径保持不变。** 从 V3 批次开始，两个阶段的元数据显式记录 `projection_version=extraction-projection-v1`。V1、V2 的投影使用相同的逻辑，历史文件不补写。按[V3 开发集复测报告](../reports/week5-extraction-v3.md)分别核对模型识别和服务提交限制。预算拦截仍计入原分母。

| 场景 | 模型原始投影 | 服务校验后 |
| --- | --- | --- |
| 明确输出规范码 `bicycle` | `["bicycle"]` | `["bicycle"]` |
| 明确输出已登记的 `bike` | `["<unknown>"]` | 按码表精确归一为 `["bicycle"]` |
| 明确输出未登记的交通词 | 只保留占位符 | 不采纳，按 `TRANSPORT_UNKNOWN` 追问 |
| 交通状态为 `ambiguous` 且值为 `null` | 无明确值 | 保留追问，不从文字猜测交通码 |

原始阶段检查模型能否直接输出规范码，因此不在投影时替模型修正别名。已保存的占位符不能逆推出某个原词。若将来更改投影规则，需要单独标记版本并在开发集上重新评测。

**服务规则待 B 复核。** [接口契约第 2.11 节](api-contract.md#211-自然语言抽取个人偏好草稿)区分明确枚举与泛泛同意。禁忌字段未提及返回 `TABOO_MISSING`，已提及但无法映射返回 `TAG_UNKNOWN`，包括 `ambiguous` 且值为空。二者的字段级追问相同，原因码通过独立回归检验。用下列命令可以离线复验，无需配置 API Key。

```powershell
python -m unittest discover -s tests -p "test_*extraction*.py"
python -m scripts.capture_extraction
```

**冻结前核对。** 在同一提交上核对服务版本、模型请求名和可取得的构建号、完整提示摘要、规则指纹、投影版本、码表、数据及评分脚本。保留集由 D 在各方回签并冻结后独立运行。核对两个阶段的运行编号相同，且均满足 `attempted=10`、`not_run=0`。只报告实测结果，未约定阈值前不作达标判断。
