---
name: create-pptx-theme
description: 为 PPTX Workbench 新增或改版可编辑教学主题包。适用于制作成套原生 PPTX 样板、槽位清单和选型预览，并验证与基准课程的兼容性。日常根据已有主题制作一节课时无需使用。
---

# 制作教学主题包

在包含 `AGENTS.md`、`benchmarks/`、`src/` 的项目根目录工作。交付到 `benchmarks/themes/<theme_id>/`，保持已有课程和其他主题不变。添加主题无需修改产品代码或调用课件生成模型。

## 1. 先决定样板能承载什么

- 读 `benchmarks/README.md`。对照 `benchmarks/themes/academic/manifest.json` 与其中的封面、双图、长文、数据页预览，理解当前槽位。以 `src/schemas.py`、`src/tools/templates.py` 和两个 Agent 的实际读写为准。
- 新主题用独立的英文短名，如 `geo-atlas`，与目录名一致。先检查是否重名。已有主题改版时按 `Principle.md` 更新版本并保留前一版可复测的记录。
- 默认沿用基准规模，18 张通用样板覆盖开场、目标、过渡、概念、长文、单图、双图对比、据图比较、步骤、练习和总结。可沿用学术主题前 18 页的样板 ID、用途和分组，重新设计构图与容量。再做 6 张主题特色样板，含一张可编辑的数据表页。用户指定其他规模时按要求调整。
- 用四门课程的 `content.json` 核对每种 `intent`、分组数、图数和有无表格的组合。用途必须能匹配课程中的实际词，如地图判读页可用“观察”和“推理”。检查特色样板能否进入候选。每页只取前三个，依次比较需要压缩的正文组数、适配最差的图片槽和用途在 `suitable_for` 中的位置。

## 2. 定下视觉与示例内容

先浏览全部课程的选题和素材说明，选择独立的示例情境。例如课程用“蒸发与沸腾”做双图比较，样板可用“地球与月球”演示同一种结构。先设计封面、常规讲解、密集对照三页，检查标题层级、正文行宽、留白、图文比例与投影对比度，再扩展全套。基准为 16∶9。用母版、主题色和统一字体维持一致性，用构图和信息层级区分页型。

特色页要体现学科任务。例如地理可用地形剖面读图、两地气候对比、观测记录表。用真实长度的中文问题、限定条件、单位和讲解句，模拟数据明确标注。避免只改颜色、整页截图、无意义占位词和把当前课的知识结论固化为装饰。

需要配图时选用原创、已获授权或可分发的素材，记录来源。可生成统一风格的无字插图。坐标图、定量关系和地图标注须依据数据核对。图片等比裁切，保留关键细节。

按 `Principle.md` 独立制作示例图。禁止将任何课程原图或其改名、裁切、缩放、转码等变体用于模板、装饰或预览。只交付 `template.pptx`、`manifest.json` 和 `previews/`，不创建主题级 `assets/`。把示例图作为可替换的独立图片对象嵌入 PPTX，临时源图放在 `.work/`。

## 3. 同时制作原生文件与清单

优先用可用的 PptxGenJS 或 python-pptx，在 `.work/` 写本次生成脚本。每新增一个可替换对象，就用同一个键设置对象名并登记到该页 `slots`，避免事后猜测映射。PptxGenJS 用 `objectName`，python-pptx 用 `shape.name`。正文、表格、图片分别使用原生对象，替换对象保留在幻灯片顶层。固定序号和装饰不进槽位。

交付 `template.pptx` 和 UTF-8 的 `manifest.json`。沿用现有清单字段，尤其注意以下约束。

- 顶层含 `theme_id`、字符串 `version`、中文 `name`、`template_file` 与 `samples`。每页 `sample_id` 唯一，`source_slide` 按放映顺序从 1 开始，`preview` 为 `previews/<sample_id>.png`。
- 每页声明 `name`、`suitable_for`、`content_structure`、`section_count`、`supported_elements`、`required_image_count` 和 `slots`。对象名在页内唯一，`object_name` 与实际对象逐字一致。
- 每页一个 `title`。按内容顺序登记每组小标题和正文，单组用 `label, body`，两组用 `left_title, left_body, right_title, right_body`，三组用 `item1_title, item1_body` 依次类推。每组恰好一个以 `body` 结尾的正文槽。不要把槽位按字母重新排序。
- 所有槽位都填写 `visual_role` 和 `content_guidance`。角色从 `title`（页标题）、`heading`（分组标题）、`primary_focus`（主视觉重点）、`supporting`（辅助解释）、`illustration`（图）和 `data`（表）中选择。结合真实预览写一句能复用于其他课程的填写建议。例如关系式样板的主槽放完整公式，辅助槽写前提和含义。不要照抄示例内容。
- 文本槽声明 `type=text`、`line_chars`、`max_lines` 和 `font_size`。在可替换文字上显式设置字号，按首段首个文字片段的实际磅值登记。可用文本框净宽（英寸）乘 70 再除以字号（磅）向下取整，初估每行汉字数。用实际字号和长句试排后收紧容量，别为通过检查虚增数字。
- 图槽按原生对象的展示框登记 `width_pt`、`height_pt`（EMU 除以 12700，保留三位小数）和 `aspect_ratio`（原生宽度除以高度，保留六位小数）。不要使用示例图片的像素尺寸。核对横幅、近方形图和双图，确保坐标图有完整展示的候选。
- 图片槽声明 `type=image`，单图用 `image`，双图按 `left_image, right_image` 排列，与课程的 `asset_ids` 顺序一致。表格页用 `title, label, body, table`。表格槽声明 `type=table` 与实际 `rows, columns`，现有基准需要 3 列、最多 6 行含表头。程序会保留原表题和原始数值。

## 4. 渲染、检查、交付

预览必须由当前模板渲染。与成品导出共用 Docker Compose 管理的 LibreOffice 服务。脚本需要 Pillow 和 pypdfium2，缺少 Python 库时仅在本次制作环境中安装。以下命令在项目根目录执行，替换示例目录名。服务已就绪时跳过第一条命令。

```powershell
docker compose up -d --build --wait libreoffice
python .agents/skills/create-pptx-theme/scripts/render_previews.py benchmarks/themes/geo-atlas
python -m unittest discover -s tests -v
```

- 打开 `.work/<theme_id>-overview.jpg` 看全套节奏，逐页查看 `previews/` 的实际 PNG。核对重叠、换行、字体替换、图片变形、重复布局、表格可读性与图文对应。改动模板后重新渲染，勿直接修预览图。
- 对照课程原图和样板总览，排除同源图片。离线测试按 SHA-256 比对课程原图与 PPTX 内嵌媒体、预览，只能发现完全相同的文件。遇到重复时换用独立示例图，更新相关样板文字并重新渲染，保留课程原图。
- 离线测试自动发现新增目录，核对原生对象并用四门课试填首选样板。遇到无候选、文字超量或图槽错位，先定位课程、页号及槽位，修正版式与清单。保留原有课程和测试要求。另核对特色页是否被候选覆盖。离线验证不能代替真实模型选型和成品渲染。
- 更新 `benchmarks/README.md` 的主题索引、代表页链接和素材来源。报告主题 ID、版本、页数、预览、测试与未验证项。临时源文件、PDF 和审阅图留在工作区之外或被忽略的 `.work/`。遵循仓库的中文提交及发布授权约定。
