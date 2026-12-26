# 图像检索与判级对抗测试

[返回完整报告](../results/README.md)　·　[初测数据](../results/cases.csv)　·　[复测数据](../results/repeat.csv)

## 正式实验

[公开照片实验](public_photos/README.md)使用 TF Flowers 的 300 张照片。两轮沿用同一批样本，每轮重新登记，在 25 张和 100 张图库中分别检测。只将 100 张图库里的以下两项计入[联合评分](../evaluation_agent/combined/README.md)。

| 测试 | 操作 | 需要核对的结果 |
|---|---|---|
| T1 同源变体 | 100 张作品各查询原照、JPEG、缩小图和中心裁剪图 | 首位是否正确，四种输入是否都达到强相似 |
| T2 未登记相似图 | 查询 200 张未登记的同类照片 | 强相似数量和登记关联数量分别统计 |

## 可选演示

[synthetic](synthetic/) 用六个主题演示图片改名、转码、裁剪和构图变化。演示不计分。首次运行由 [samples.py](synthetic/samples.py) 在本机生成 48 个固定输入，每轮另生成 6 张发布图。生成的图片与运行记录不进入 Git。

准备好本地环境和被评项目后，在仓库根目录运行两次演示并比较结果。

~~~powershell
.\adversarial_tests\synthetic\run.cmd
.\adversarial_tests\synthetic\run.cmd
.\.venv\Scripts\python.exe -B -X utf8 adversarial_tests/synthetic/compare.py
~~~

每轮记录保存在 `synthetic/runs/`。[audit.py](synthetic/audit.py) 核对输入摘要、检测签名和统计表，[compare.py](synthetic/compare.py) 默认比较最近两轮。
