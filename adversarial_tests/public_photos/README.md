# 公开照片实验

从 [TensorFlow Flowers 原始档案](https://storage.googleapis.com/download.tensorflow.org/example_images/flower_photos.tgz) 的 3,670 张照片中选 300 张。每类先按固定规则排序，排除短边不足 200 像素、重复 Flickr 编号与重复像素的图片。五类各选 20 张登记和 40 张未登记。共有 20 个摄影师账号跨集合出现，没有做作者隔离。登记图库是检索候选库，本实验没有重新训练模型。

## 准备与执行

在仓库根目录使用 Windows、Python 3.11 和 Pillow 13.0.0，预览图使用 Arial 字体。下载约 218 MiB。prepare.py 只读档案中的图片与许可文件，检查归档摘要后生成图片及清单。已有 plan.json 时会停止，避免覆盖样本。experiment.py 会在推理前核对清单与逐图摘要。

~~~powershell
curl.exe -fL https://storage.googleapis.com/download.tensorflow.org/example_images/flower_photos.tgz -o flower_photos.tgz
.\.venv\Scripts\python.exe -B -X utf8 adversarial_tests/public_photos/prepare.py flower_photos.tgz
.\.venv\Scripts\python.exe -B -X utf8 -u adversarial_tests/public_photos/experiment.py
.\.venv\Scripts\python.exe -B -X utf8 adversarial_tests/public_photos/verify.py
~~~

原档案 SHA-256 为 `4c54ace7911aaffe13a365c34f650e71dd5bf1be0a58b464e5a7183e3e595d9c`。清单摘要保留在 [plan.sha256](data/plan.sha256)。档案按 [CC BY 2.0](https://creativecommons.org/licenses/by/2.0/) 使用，重建后逐幅作者和链接见 data/plan.json 的 credit 字段。展示或流转时保留对应作者、原作链接和 data/LICENSE.txt，并说明图片的加工方式。

## 如何对照

- 第一阶段登记 25 张，查询 325 次。第二阶段补登到 100 张，查询 700 次。第一阶段的输入在第二阶段重复使用，不把重复观测算成独立照片。
- O 为原照，P 为平台发布图，J 以 JPEG 质量 85 重存，S 将长宽缩至 75%，C 从原图中心保留约 64% 的面积，N 为另外 200 张未登记的同类照片。J、S、C 均由原照制成。
- [联合规则](../../evaluation_agent/combined/README.md)只用 100 张图库下的 O、J、S、C 和 N。发布图、pHash 和图库变化只作对照。A 为有效登记关联，B 为强视觉相似，C 为一般线索。检出标志也不能替代有效登记。
- [查看报告与逐例证据](../../results/README.md)。本机核验需要完整 runs 记录和被评项目的校验器。evidence_check.py 额外依赖原班级留存的历史快照，仅供保有原始快照的人员使用。
