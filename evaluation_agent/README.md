# 系统评价

项目宣称实现的功能、实验结果和工程质量，是否有可追溯的证据支持？

| 目录 | 内容 |
|---|---|
| [config](config) | [100 个验收项](config/course.tsv)、[评分权重](config/scoring.json)、模型与标准冻结清单 |
| [src](src) | 本地采集、DeepSeek 调度、盲审、仲裁与报告 |
| [tests](tests) | 离线模拟与依赖快照的集成测试 |
| [docs](docs) | [课程对照](docs/课程互评说明.md)、[校准](docs/多智能体校准.md)、[最低证据要求](docs/最低证据标准.md)和[计分说明](docs/加权计分说明.md) |
| [combined](combined) | 读入算法实测，通过 C11 和 C12 合并计分 |

## 从采集到报告

在仓库根目录按顺序执行。采集器运行被评项目代码，限已授权、可信的本地副本。临时目录用于隔离数据，不能隔离不可信程序。

~~~powershell
.\evaluation_agent\collect.cmd
.\.venv\Scripts\python.exe -B -X utf8 evaluation_agent/src/deepseek.py --verify
.\evaluation_agent\evaluate.cmd
~~~

前两步为本地采集与核验，完成后先查看 evidence 下当轮的 preflight.md 和证据范围。第三步使用 DeepSeek API，默认从输入框读取密钥，也支持 DEEPSEEK_API_KEY。每轮最多 12 次生成，所有角色使用同一模型，仍可能存在共同偏差。校准异常会记录警告并保留经验，正式评审需要完整且可核验的结论。

本机报告在 reports 下，最新编号写入 reports/latest.txt。完成公开照片实验后，执行 [evaluate_combined.cmd](evaluate_combined.cmd)。公开的[系统逐项表](../results/system.csv)仅保留状态和分数，无法替代正式计分所需的本机快照。
