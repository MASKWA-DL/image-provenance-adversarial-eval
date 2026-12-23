# 图像溯源系统对抗测试与智能评价

围绕一个本地图像溯源平台，结对小组做两件事。第一，核对功能与工程文档中的承诺是否有可复查的运行证据。第二，检查同一作品改变尺寸或构图后能否被认出，以及不同作品相似时会不会被误认为同源。

| 从这里开始 | 方法 | 直接看结果 |
|---|---|---|
| [系统评价](evaluation_agent/README.md) | DeepSeek 四个专项会话、盲审、按需仲裁和本地计分，覆盖 100 项 | [逐项评价](results/system.csv) |
| [算法鲁棒性](adversarial_tests/README.md) | 合成样本用于演示，300 张公开照片用于同源检索和相似图区分 | [1,025 次检测汇总](results/summary.md) |
| [联合计分](evaluation_agent/combined/README.md) | 在 C11、C12 原有 10 分内纳入实测，其余 98 项不变 | [分数及限制](results/README.md) |

**组内试评为 85.00 / 100。** 原系统评价为 87.50。100 张登记作品的四种输入都找对了首位，其中 76 组在四种条件下都达到强相似。200 张未登记照片中 1 张达到强相似，0 张被错误登记为 A 级。强相似仅提供视觉线索，不能直接判断作者或权属。联合规则由本组在看到结果后提出，未经教师核定。

## 快速复核

在仓库根目录使用 Python 3.11，下面三条命令不需要密钥、模型或目标项目。第一条复核已发布表格的计分，后两条运行本地测试。依赖外部项目或私有快照的测试会注明跳过。

~~~powershell
python -B -X utf8 results/recalculate.py
python -B -X utf8 -m unittest discover -s evaluation_agent/tests
python -B -X utf8 -m unittest discover -s evaluation_agent/combined
~~~

## 完整复跑

在 Windows 上使用以下目录关系。被评项目由项目方另行提供，需包含原始历史评测材料、已冻结阈值和本地模型。此仓库只发布评价组的代码、合成图片、测试设计和脱敏统计。

~~~text
image-provenance-adversarial-eval/
├── evaluation_agent/       系统评价、量表、校准与联合计分
├── adversarial_tests/      算法测试及样本生成
├── results/                公开结果与离线复算
├── llm-content-trust-trace/  本机提供，Git 忽略
└── .venv/                    本机环境，Git 忽略
~~~

1. 使用 Python 3.11 创建 .venv，按目标项目的 requirements-platform.txt 和设备说明安装依赖。准备好 TrustMark-Q、DINOv2 和生成模块需要的权重。模型校验值见 [models.json](evaluation_agent/config/models.json)。
2. 先按[系统评价步骤](evaluation_agent/README.md)采集并核验已授权的本机项目。在线评审会把筛选后的证据发送给 DeepSeek，并产生 API 费用。在使用前确认材料允许外发，密钥只通过本地输入框或环境变量提供。
3. 按[公开照片步骤](adversarial_tests/public_photos/README.md)准备数据，运行同一版本的目标项目。算法测试不调用外部模型服务。
4. 运行 `evaluation_agent\evaluate_combined.cmd`，从本轮完整记录生成可展开的联合报告。缺少本地证据时请使用上方的离线复核命令。

原始评审会话、运行快照、测试密钥、用户输入、对方源码与模型均留在本机。公开照片按原档案的 [CC BY 2.0](https://creativecommons.org/licenses/by/2.0/) 署名，在本地重建时保留原始许可及逐图来源。
