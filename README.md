# 同行计划

面向大学生多人出行的协作项目：汇总时间、预算、交通和偏好，比较候选行程，记录成员确认，并展示降雨等变化对行程的影响。

## 项目入口

- [GitHub 仓库](https://github.com/Ludywusy/tongxing-plan)
- [演示与离线资料](docs/prototype.md)
- [共享样例与状态约定](docs/decisions.md)
- [Flutter 与 FastAPI 接口契约（待复核）](docs/api-contract.md)
- [第二周共享房间服务启动与联调](docs/week2-backend-run.md)
- [第二周 Android 客户端与安装包](docs/week2-android.md)
- [第六周行程变更接口、样例与四机联调](docs/week6-backend-handoff.md)
- [数据说明](research/README.md)
- [D 组 POI、交通与质检报告](reports/week2-data-quality.md)

## 获取项目

```sh
git clone https://github.com/Ludywusy/tongxing-plan.git
cd tongxing-plan
```

## 目录

| 目录 | 用途 |
| --- | --- |
| `docs/` | 使用说明、演示与离线资料入口 |
| `algorithm/` | 候选约束检测 |
| `backend/` | FastAPI 共享房间、成员凭证及 SQLite 持久化 |
| `mobile/` | Flutter Android 客户端，含联机房间和离线四身份体验 |
| `core/` | 行程状态与变更处理 |
| `tests/` | 状态及变更测试 |
| `scripts/` | 演示脚本 |
| `schemas/` | 数据格式与输入约束 |
| `fixtures/` | 固定合成样例 |
| `research/` | 调研汇总与匿名摘要 |

## 测试命令

使用 Python，在仓库根目录运行对应模块的测试：

```sh
# 候选约束测试
python -m unittest discover -s algorithm -p "test_*.py"

# 状态与变更测试
python -m unittest discover -s tests -p "test_*.py"

# Android 客户端（在 mobile/ 内）
flutter pub get
flutter analyze
flutter test
```

命令发现各目录中的 `test_*.py` 文件；实际测试数量取决于检出版本中的测试文件。

## 演示与验收

在仓库根目录运行 `python -m scripts.demo_trip_flow`，用[共享样例](fixtures/demo-trip.json)查看候选硬冲突、四人确认及模拟降雨后的行程更新。

第一周另外验收一台 Android 真机断网切换四个本地身份。调试 APK 及安装说明见[演示与离线资料](docs/prototype.md)，真机结果由 C 登记。第二周[联机验收](docs/week2-handoff.md)用四台 Android 手机在同一个房间提交偏好并查看进度和汇总。

## 数据说明

仓库仅保存调研汇总、匿名摘要和明确标注的合成样例。问卷逐行答卷、原始导出及可识别个人的信息留在团队受限资料区，受限资料的访问链接不公开。

演示数据注明来源、更新时间和模拟标记；金额使用整数分，时间使用带时区的 ISO 8601 格式。详细约定见 [数据说明](research/README.md)。

`.gitignore` 排除环境文件、密钥、缓存及受限调研资料；`.env.example` 只允许放空值或示例占位符。
