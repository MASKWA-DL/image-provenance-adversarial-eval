# 算法鲁棒性测试

本组选择 E3 受控对抗，围绕两个问题验证现有视觉判级逻辑。第一，同一作品经过正常处理后能否找对登记原图并达到强相似。第二，从未登记但画面接近的照片会获得什么证据等级。这里没有要求实施组新增功能。

| 样本集 | 用途 | 运行入口 |
|---|---|---|
| [合成样本](samples/manifest.json) | 6 个主题，48 个固定输入和当轮 6 张发布图，每轮另测 6 次定位 | [run.cmd](run.cmd) |
| [TF Flowers 公开照片](public_photos/README.md) | 100 张登记、200 张未登记，比较 25 张与 100 张图库 | [experiment.py](public_photos/experiment.py) |

![合成图片预览，按行依次为登记原图、相似构图、不同布局、异题对照](samples/index.png)

## 合成样本操作

在仓库根目录准备好被评项目和本地模型。运行两轮可比较跨轮稳定性。每轮仅登记 O 目录中的 6 张图片，使用该轮平台生成的 P 图验证水印。其余输入包含 JPEG 85、无损 WebP、同字节改名、轴对齐裁剪、同模板新图及异题对照。

~~~powershell
.\adversarial_tests\run.cmd
.\adversarial_tests\run.cmd
.\.venv\Scripts\python.exe -B -X utf8 adversarial_tests/compare.py
~~~

脚本将各轮结果写入本地 runs。audit.py 核对输入摘要、检测签名和统计表。compare.py 默认比较最近两轮。已知原图条件下的定位以交并比 0.5 作为辅助观察线。合成组不参与联合计分。可直接查看[第一轮](../results/synthetic-20261221T132600569642Z.md)与[第二轮](../results/synthetic-20261221T132831184864Z.md)的汇总。
