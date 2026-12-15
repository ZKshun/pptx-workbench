# 第一阶段基准数据

四份教学内容稿和三套主题包可交叉组合。课程 1.1 保留原有教学内容和原图，在素材记录中增加像素宽高、类型、显示方式和观察重点。图片顺序与内容分组顺序一致。每份内容稿与配图均可独立于主题包使用。

坐标图使用 `contain` 完整保留坐标轴与刻度。照片和插画使用 `cover` 估算铺满图槽时的裁切风险，由设计 Agent 结合缩略图和 `visual_focus` 判断。第一阶段只评估选版，原图不会被裁剪。

| 课程 | 页数 | 重点检查 | 参考资料 |
| --- | ---: | --- | --- |
| [汽化和液化](lessons/physics/content.json) | 20 | 双图比较、气压条件、模拟实验数据 | [OpenStax Physics 11.3](https://openstax.org/books/physics/pages/11-3-phase-change-and-latent-heat) |
| [一次函数的图象与性质](lessons/mathematics/content.json) | 18 | 公式、坐标、斜率与图文对应 | [OpenStax College Algebra 2e 4.1](https://openstax.org/books/college-algebra-2e/pages/4-1-linear-functions) |
| [绿色植物的光合作用](lessons/biology/content.json) | 22 | 对照实验、证据边界、净交换量 | [OpenStax Biology 2e 8.1](https://openstax.org/books/biology-2e/pages/8-1-overview-of-photosynthesis) |
| [春](lessons/chinese/content.json) | 18 | 精读、听觉层次、长段节选与仿写 | [朱自清《春》](https://zh.wikisource.org/zh-hans/春_(朱自清)) |

参考资料核查于 2026-12-14。教学活动、题目、讲者备注为本项目编写，课堂数据为模拟值。物理、生物和语文配图由 AI 生成，用于课堂示意，数学图象按解析式绘制。

## 主题包

每套包含 18 张通用样板和 6 张特色样板。清单提供原生页码、对象名、候选条件和预览路径。每个槽位描述视觉角色和填写建议，文字槽记录字号与容量，图片槽记录宽高（pt）和比例。字体由本机提供，缺少字体时显示可能有差异。预览由 LibreOffice 渲染，未填入模型生成的文案。

| 主题与版本 | 模板与清单 | 双图示例 | 特色示例 |
| --- | --- | --- | --- |
| 学术理性 1.3 | [模板](themes/academic/template.pptx) · [清单](themes/academic/manifest.json) | [地球与月球](themes/academic/previews/comparison-images.png) | [影长记录](themes/academic/previews/experiment-table.png) · [控制变量](themes/academic/previews/variables.png) |
| 自然探索 1.2 | [模板](themes/nature/template.pptx) · [清单](themes/nature/manifest.json) | [海星与螃蟹](themes/nature/previews/comparison-images.png) | [田野手记](themes/nature/previews/field-note.png) · [潮池观察](themes/nature/previews/field-table.png) |
| 人文雅韵 1.2 | [模板](themes/humanities/template.pptx) · [清单](themes/humanities/manifest.json) | [帆影与江亭](themes/humanities/previews/comparison-images.png) | [批注精读](themes/humanities/previews/close-reading.png) · [画面赏读](themes/humanities/previews/landscape.png) |

主题只交付 `template.pptx`、`manifest.json` 和 `previews/`。2026-12-14 为三套主题单独生成了天文、潮池和秋江插图，均为 AI 课堂示意图，直接嵌入模板。课程原图保存在 `lessons/<lesson_id>/assets/`，与主题示例图保持[相互独立](../Principle.md)。运行 `python -m unittest discover -s tests -v` 检查文件重复，并人工比对画面以排除同源变体。

复测视觉信息补充前的课程 1.0 和主题请使用 Git 提交 `b2225d7` 的数据和程序。更早的主题示例图改版前版本见 `a1d0116`。首次模型联调使用的学术理性 1.0 见 `e19192f`。

按 Git 版本保留原始数据。修改数据时更新对应版本号，保留历史提交。比对时固定课程、主题和数据哈希，单独更换模型或修改 Agent。
