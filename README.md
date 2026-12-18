# PPTX Workbench

面向教学课件的多 Agent PPTX 生成工程。v1 第一阶段从教学内容稿与可编辑样板库生成页面制作稿，第二阶段复用制作稿导出原生可编辑的 PPTX 和逐页 PNG。

## 开发进度

- [多分支并行开发与协作约定](docs/11-多分支并行开发与协作约定.md) · [Issue #10](https://github.com/ZKshun/pptx-workbench/issues/10) · v1、v2、v3 的职责、数据交接、阶段合并与公共 Skill 和规则同步。
- [v2 第三阶段 · 自动试填与效果验证](docs/15-v2第三阶段-自动试填与效果验证提案.md#8-实施与验证) · [Issue #17](https://github.com/ZKshun/pptx-workbench/issues/17) · 从分析草稿生成可编辑测试稿、预览与复核清单。三套主题共试填 165 页，支持局部复测和中断恢复。
- [v2 第二阶段 · 模板规划 Agent](docs/12-v2第二阶段-模板规划Agent.md) · [Issue #11](https://github.com/ZKshun/pptx-workbench/issues/11) · 分析原生对象，复核教学用途，比较相似页面，输出逐页决策和候选清单。支持按批次恢复和基准评估。详见[图槽和用途复测结果](docs/12a-v2第二阶段-教学用途与图片槽位优化提案.md#6-实施与验证)。
- [v2 第一阶段 · 教学 PPTX 解析工具](docs/10-v2第一阶段-解析工具.md) · [Issue #9](https://github.com/ZKshun/pptx-workbench/issues/9) · `template_build/` 独立解析教学原稿，输出页面结构和逐页预览。与 `src/` 共用 `shared/render.py`。
- [第一阶段开发说明](docs/05-v1第一阶段-页面设计与制作.md) · [Issue #4](https://github.com/ZKshun/pptx-workbench/issues/4)
- [第二阶段开发说明](docs/08-v1第二阶段-PPTX导出与预览.md) · [Issue #7](https://github.com/ZKshun/pptx-workbench/issues/7) · 导出流程、运行方法、四门课件的验收结果和局限。
- [PPTX 导出引擎选型](docs/09-PPTX导出引擎选型.md) · [Issue #8](https://github.com/ZKshun/pptx-workbench/issues/8) · 已采用 pptx-automizer 0.9.4。
- [项目开发原则](Principle.md)
- [基准数据与样板预览](benchmarks/README.md) · 四份课程、三套可编辑主题包
- [目录与代码阅读顺序](docs/05-v1第一阶段-页面设计与制作.md#第一阶段目录与阅读顺序) · 跟着物理第 13 页理解两个 Agent 的分工

## 新增主题包

在仓库内开启 Codex 对话，使用项目技能 [`$create-pptx-theme`](.agents/skills/create-pptx-theme/SKILL.md)。

> 使用 $create-pptx-theme 为初中地理增加一套地图册风格的可编辑教学主题包，完成样板、清单、预览和四门课程的离线验证。

## 快速验证

在仓库根目录使用 Python 3.11 或更高版本和 Node.js（实测 22）。以下命令安装依赖并运行离线测试。离线测试和第一阶段均无需启动 Docker。

```powershell
python -m pip install .
npm ci --ignore-scripts
python -m unittest discover -s tests -v
```

联网运行前在环境中设置 `DEEPSEEK_API_KEY`。设计 Agent 向 DeepSeek 发送课程内容、所用素材的说明与缩略图、候选样板信息和预览。制作 Agent 逐页发送教学内容、设计结果、槽位要求及选中的样板预览。调用按模型服务计费。

```powershell
python -m src.main --lesson physics --theme academic
```

在 `outputs/<run_id>/` 中，`model.json` 记录模型参数和版本，`design.json` 记录选型，`production.json` 保存完整页面制作稿。SQLite 记录位于 `outputs/workbench.db`。

## 导出已有制作稿

成品和主题包预览共用 Docker Compose 管理的 LibreOffice 服务，无需在宿主机安装 LibreOffice。启动 Docker 后，在仓库根目录构建并启动服务。服务已就绪时只需执行第二条命令，把 `<run_id>` 换成第一阶段输出的目录名，无需模型密钥。

```powershell
docker compose up -d --build --wait libreoffice
python -m src.exporter.export --run-id "<run_id>"
```

服务仅在本机 `127.0.0.1:3090` 提供转换。用 `docker compose ps libreoffice` 查看状态，用 `docker compose stop libreoffice` 停止。详见[第二阶段运行方法](docs/08-v1第二阶段-PPTX导出与预览.md#运行方法)。

成品保存在同一目录的 `presentation.pptx` 与 `previews/`。重新导出成功会替换这两项，手动编辑过的成品请先另存。保留对应版本的 `benchmarks/lessons/` 与 `benchmarks/themes/`，程序会核对文件指纹。

## 项目目标

- 调研 CC、Codex、Kimi 和 PPTAgent 的 PPTX 生成方法，结合既有 AIWorkbench 的经验重新规划工程。
- 优先改善课件的视觉与排版质量。
- 保留流水线式多 Agent 协作，将 PPTX 模板数据库纳入规划。
- 讲清生成中间产物、模板复用、修改和质量检查的关系，保持方案简洁。

## 调研记录

- [首次调研与讨论记录](docs/01-调研记录.md)：已确认需求、参考来源、初步发现和待讨论方案。
- [中间数据与样板选择](docs/02-中间数据与样板选择.md)：两份 JSON 稿件、主题包 manifest，以及页面设计 Agent 的选型流程。
- [模板分析与样板入库](docs/03-模板分析与样板入库.md) 介绍如何从精选教学 PPTX 中提取样板，完成试填、人工确认和入库。
- [教学课件生成流水线](docs/04-教学课件生成流水线.md) 说明多 Agent 如何协作生成课件，以及如何复核内容、导出 PPTX 和返修问题页面。
- [课件生成基准评测提案](docs/06-课件生成基准评测提案.md) · [Issue #5](https://github.com/ZKshun/pptx-workbench/issues/5) 记录四组对照实验、评分建议和首批复查案例，留待后续建设。
- [主题包检索与整课适配提案](docs/07-主题包检索与整课适配提案.md) · [Issue #6](https://github.com/ZKshun/pptx-workbench/issues/6) 讨论如何根据教师需求和整套教学内容选择主题。第一阶段继续手动指定。
- [协作约定](AGENTS.md)：当前工作范围、记录原则和中文提交要求。

历史方案保留调研时的建议。实际开发范围以对应阶段的开发说明为准。

## 许可证

本仓库原创内容采用 [MIT License](LICENSE)。外部 skill、运行库、模板与素材遵循各自的许可证，本仓库不包含这些外部资产。
