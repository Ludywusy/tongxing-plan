# 第四周 D｜抽取评测与候选复核

**2026-12-08（北京时间）｜离线交付初稿。** 在 GitHub 基线 `bc46c99` 上准备。样例、评分脚本和离线回归已执行；**模型服务未调用，准确率待测，三套服务端实发候选未收到，不能写作 0/3。**

## 样例与标注

[样例文件](../fixtures/week4-extraction-cases.json) `d-extraction-0.1.0`：40 条合成输入，30 条开发集、10 条保留复验集；正常 9，缺项 9，歧义 8，冲突 6，边界 8。全部用固定房间日期 `2026-12-05`、时区 `Asia/Shanghai`，不使用原始答卷。保留集未用于调模型或提示；共享文件不是盲测密卷，若实现人员已看过或用于调参，另准备独立保留集。

覆盖 `available_windows / budget_cap / budget_basis / allowed_transport / taboo_tags`。`exact` 为明确字段值；`missing / ambiguous / conflict` 没有可提交的确定完整值。组总额、半个时间窗等可保留在解释中，但不充作完整人工标准；显式无禁忌为 `[]`，完全没提须追问。对明确但不满足首版提交口径（整组或不含交通）的预算，保留能确定的语义，仍应追问以完成表单。`follow_ups` 标注需要追问的**字段集合**，不限制具体话术；`budget_basis` 一项可能要同时问范围和往返。可选兴趣不计入本版准确率；接口字段、状态和允许映射仍需 B 回签，这不是生产 DTO。

## 复跑与取样

```powershell
.\.venv\Scripts\python.exe -B -m scripts.evaluate_week4_extraction
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -p 'test_d_week4_week5_qa.py'
.\.venv\Scripts\python.exe -B -m scripts.evaluate_week4_extraction --capture PATH_TO_CAPTURE.json --split development
```

前两条已经过本地验证。第三条是给实际联调预留的**离线评分**入口，不会请求模型或上传文本。拿到 A 的服务后，以同一组输入分别保存原始模型输出、服务校验结果、用户补答结果，记录请求用例、阶段、模型、提示、规则和数据版本。原始证据与投影分开保存；投影应由已确认的映射产生，不能看过标准答案后补修模型输出。对模型或服务阶段分别归档投影 JSON（不公开凭证和原始用户文本），最小结构如下：

```json
{
  "dataset_version": "d-extraction-0.1.0",
  "split": "development",
  "stage": "service_validated",
  "run_kind": "synthetic",
  "model_version": "none-demo-only",
  "prompt_version": "none-demo-only",
  "command": "synthetic example; no model requested",
  "observations": [
    {"case_id":"D04-07","status":"ok","fields":{"taboo_tags":null},"follow_ups":["taboo_tags"],"duration_ms":20},
    {"case_id":"D04-02","status":"timeout","duration_ms":1000}
  ]
}
```

`stage` 用 `model_raw` 或 `service_validated` 各跑一次；`after_user` 不与补答前标准混计，另在真机表记录是否最终确认提交。`run_kind=real` 只用于真实调用的采集。`ok` 指内容能映射为结构化输出，不等于抽对，`timeout / upstream_error / invalid_response` 均要记。`fields` 表示确定完整字段：未定为 `null` 或缺键，已明确无禁忌填 `[]`；正式输出如果能保留标记清楚的部分信息，投影不可把它升级为完整值。保留所有已尝试 ID，禁止重复、跨集；有重试记在原始日志，正式对比预先选定同一请求规则，结果表每条只录一条（首轮失效另留证据）。

| 指标 | 分子与分母 | 目前结果 |
| --- | --- | --- |
| 字段准确率 | 在已尝试样本中，标准为 `exact` 的匹配字段数／ `exact` 字段数。漏提、错值、超时均不计正确；未运行另列。排序不同的独立列表、同一绝对时间的时区表达视为相同。 | 待实际抽取；本次未算 |
| 追问覆盖 | 正确追问的字段数／已尝试样本应追问的字段数；另列多问和漏问。超时样本该问未问计漏问。 | 待实际抽取 |
| 无依据补值 | 成功响应内，标准非 `exact` 却输出确定完整值的次数／这些非 `exact` 字段总数。 | 待实际抽取 |
| 有效响应与耗时 | 可结构化的响应数／已尝试请求；按结果分类，另列采到的最小／最大耗时和条数。分母为 0 输出 `null`，不是 0%。 | 未请求；无准确率数字 |

本地使用手工构造的正确输出、单位错（80 误作 80 分）、未知误补 `[]`、多问和超时验证计数，不是模型表现。用例扩充或标注改动应变更数据版本并重跑开发集与冻结后的保留集。

## 三案和实机待补

| 待收 | 独立验收的证据 |
| --- | --- |
| B：同一批次实际发出的三套候选、固定四人输入、版本和逐项费用 | 逐案登记候选 ID；复核时间、营业、交通、返程、禁忌与逐人费用。补验组费尾差、等于上限和超 100 分；计「至少一项硬规则违例的实发候选数／实际复核套数」，目标 `0/3`。本地数据路线不是服务端实发快照。 |
| A：模型和提示版本、服务地址、规则版本 | 用固定样例真实采集；报告开发集和保留集各自计数、错判样例与复验。 |
| A/C：第四周联调服务、匹配 APK、四台 Android | 见[四机脚本](../docs/week4-four-device-test.md)。本地自动化不计为真机。 |
