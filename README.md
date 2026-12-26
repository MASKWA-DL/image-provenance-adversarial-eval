# 图像溯源系统对抗测试与结对评价

**[阅读完整报告](results/README.md)**　·　[查看样本对照图](results/visual-cases.jpg)　·　[核对 100 项评分](results/system.csv)

本组对图像溯源平台做了系统评价与两项受控对抗测试。**结对评价建议分为 85.00 / 100**，由组内规则计算，课程成绩由教师核定。

| 关注点 | 实测结论 | 查验证据 |
|---|---|---|
| 同一作品经压缩、缩放、裁剪后还能认出吗 | 400 次均找对原作，76/100 组在四种输入下均达到强相似 | [初测明细](results/cases.csv) 中的 `100-C-G082` |
| 外观相近的其他作品会被认成已登记吗 | 200 张未登记照片中 1 张达到强相似，0 张获得登记关联 | [复测明细](results/repeat.csv) 中的 `100-N-N162` |
| 结论能否重复得到 | 同机同样本复测，1,025 对检测的五项主要结果一致 | [离线复算](results/recalculate.py) |

## 仓库导航

| 目录 | 内容 |
|---|---|
| [results](results/) | 对抗方案、缺陷影响、最终评分、样本对照图和两轮逐例数据 |
| [adversarial_tests](adversarial_tests/) | [公开照片实验](adversarial_tests/public_photos/README.md)与可选的合成样例演示 |
| [evaluation_agent](evaluation_agent/) | [评价量表](evaluation_agent/config/course.tsv)、DeepSeek 多智能体评价和[联合计分规则](evaluation_agent/combined/README.md) |

## 离线复核

在仓库根目录使用 Python 3.11 执行。只读取仓库内的表格和规则，无需密钥、模型或被评项目。

~~~powershell
python -B -X utf8 results/recalculate.py
~~~

预期两轮均为 85.00 分。脚本复用联合计分程序，以对抗实测和历史实验共同评定 C11、C12，其余 98 项沿用原评分。公开表格已去掉检测编号与输入文件摘要，复算只能核对表内结果。原始签名和运行身份需要本地原始记录才能验证。

## 完整复跑

在 Windows 上将获得授权的被评项目放在仓库根目录的 `llm-content-trust-trace/`，创建 `.venv/`，按目标项目的 `requirements-platform.txt` 和设备说明准备依赖、历史实验、冻结阈值及[本地模型](evaluation_agent/config/models.json)。

1. 按[系统评价步骤](evaluation_agent/README.md)采集证据。在线评分会把筛选后的材料发送给 DeepSeek 并产生费用，须先确认材料可外发。密钥仅通过本地输入框或环境变量提供。
2. 按[公开照片流程](adversarial_tests/public_photos/README.md)生成同一批 300 张样本，运行本地模型并核验记录。保留原始许可与逐图署名。
3. 运行 `evaluation_agent\evaluate_combined.cmd`，合并相同版本的评审和实测结果。原始会话、签名记录、被评项目和模型只保存在本机。

运行本地程序测试时，缺少私有快照或被评项目的用例会标为跳过。

~~~powershell
python -B -X utf8 -m unittest discover -s evaluation_agent/tests
python -B -X utf8 -m unittest discover -s evaluation_agent/combined
~~~
