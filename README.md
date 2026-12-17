# PPTX Workbench

面向教学课件的多 Agent PPTX 生成工程。v1 第一阶段根据教学内容稿与可编辑样板库生成页面制作稿 JSON。

## 开发进度

- [第一阶段开发说明](docs/05-v1第一阶段-页面设计与制作.md) · [Issue #4](https://github.com/ZKshun/pptx-workbench/issues/4)
- [第二阶段规划](docs/08-v1第二阶段-PPTX导出与预览.md) · [Issue #7](https://github.com/ZKshun/pptx-workbench/issues/7) · 从页面制作稿导出可编辑 PPTX 和逐页预览，尚未开发。
- [PPTX 导出引擎选型](docs/09-PPTX导出引擎选型.md) · [Issue #8](https://github.com/ZKshun/pptx-workbench/issues/8) · 对比 python-pptx 与 pptx-automizer，记录选型依据和待验证项。
- [项目开发原则](Principle.md)
- [基准数据与样板预览](benchmarks/README.md) · 四份课程、三套可编辑主题包
- [目录与代码阅读顺序](docs/05-v1第一阶段-页面设计与制作.md#第一阶段目录与阅读顺序) · 跟着物理第 13 页理解两个 Agent 的分工

## 新增主题包

在仓库内开启 Codex 对话，使用项目技能 [`$create-pptx-theme`](.agents/skills/create-pptx-theme/SKILL.md)。

> 使用 $create-pptx-theme 为初中地理增加一套地图册风格的可编辑教学主题包，完成样板、清单、预览和四门课程的离线验证。

## 快速验证

在仓库根目录使用 Python 3.11 或更高版本。以下命令安装依赖并运行离线测试。

```powershell
python -m pip install .
python -m unittest discover -s tests -v
```

联网运行前在环境中设置 `DEEPSEEK_API_KEY`。设计 Agent 向 DeepSeek 发送课程内容、所用素材的说明与缩略图、候选样板信息和预览。制作 Agent 逐页发送教学内容、设计结果、槽位要求及选中的样板预览。调用按模型服务计费。

```powershell
python -m src.main --lesson physics --theme academic
```

在 `outputs/<run_id>/` 中，`model.json` 记录模型参数和版本，`design.json` 记录选型，`production.json` 保存完整页面制作稿。SQLite 记录位于 `outputs/workbench.db`。当前阶段不导出成品课件。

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
