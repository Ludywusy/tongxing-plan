# 抽取评测采集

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

[开发集两轮结果](../reports/week5-extraction-evaluation.md)已按同一套计分规则复算。V2 对应 `preference-extract-v2` 和规则指纹 `f0231dfdfe2baa90`。后续只比较独立完整批次，并说明提示词、规则或模型版本是否变化。
