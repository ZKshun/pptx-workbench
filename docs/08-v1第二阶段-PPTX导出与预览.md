# v1 第二阶段 · 从页面制作稿到可编辑 PPTX 与逐页预览

> [项目文档](https://github.com/ZKshun/pptx-workbench/blob/v1/lxs-2026-12-14/docs/08-v1%E7%AC%AC%E4%BA%8C%E9%98%B6%E6%AE%B5-PPTX%E5%AF%BC%E5%87%BA%E4%B8%8E%E9%A2%84%E8%A7%88.md) · [GitHub Issue #7](https://github.com/ZKshun/pptx-workbench/issues/7) · 2026-12-17
>
> 本文保留初步规划原文，统一了标题层级。当前处于规划阶段，目录、接口和验收项均待实现。承接[第一阶段开发记录](https://github.com/ZKshun/pptx-workbench/issues/4)，导出库的选择见[导出引擎选型 · Issue #8](https://github.com/ZKshun/pptx-workbench/issues/8)。

我建议第二阶段的核心目标非常明确。

**将第一阶段生成的页面制作稿，稳定地转换为视觉效果良好、原生可编辑的 PPTX 文件。**

这一阶段重点解决工程化导出能力，暂时不增加新的 Agent。

## 一、第二阶段整体流程

```mermaid
flowchart TD
    A[页面制作稿 production.json] --> D
    B[主题包 manifest.json] --> D
    C[课程素材 assets] --> D

    D[导出适配器] --> E[导出工具 pptx-automizer]
    F[原生样板 template.pptx] --> E

    E --> G[成品 PPTX]
    G --> H[渲染逐页预览图]
    H --> I[人工检查生成效果]

    style D fill:#dce8ff
    style E fill:#dce8ff
    style G fill:#ffb347
    style H fill:#dce8ff
```

第二阶段主要开发三个模块。

| 模块 | 职责 | 建议技术 |
|---|---|---|
| 导出适配器 | 解析制作稿、匹配样板、转换操作 | Python |
| 导出工具 | 复制样板、修改原生对象、生成 PPTX | Node.js + pptx-automizer |
| 渲染工具 | 将成品 PPTX 转换为逐页预览图 | LibreOffice + PDF 转图片 |

## 二、三个模块具体怎么设计

### 1. 导出适配器

这是第二阶段的核心业务模块。

它需要读取以下数据。

| 输入 | 用途 |
|---|---|
| `production.json` | 获取每页最终制作内容 |
| `manifest.json` | 获取样板页码、对象名称、槽位类型 |
| `content.json` | 获取课程图片路径、图片适配策略 |
| `model.json` | 核对运行时记录的课程及主题版本、文件指纹 |

以第一阶段实际生成的**数学课程第 14 页**为例。

页面制作稿中的部分数据如下。

```json
{
  "page_id": "p14",
  "theme_id": "academic",
  "theme_version": "1.3",
  "sample_id": "photo-left",
  "bindings": {
    "title": "两种方案何时相同",
    "label": "追踪相同的纵坐标",
    "body": "绿色表示 y = x，红色表示 y = 4 − x。\n在 x = 2 时，两个函数值都等于 2。"
  },
  "assets": {
    "image": "meet"
  },
  "overrides": {
    "body": "x = 2"
  }
}
```

适配器结合 manifest 和课程素材信息，转换为类似下面的导出指令。

```json
{
  "template": "template.pptx",
  "source_slide": 9,
  "operations": [
    {
      "action": "replace_text",
      "target": "title",
      "value": "两种方案何时相同"
    },
    {
      "action": "replace_text",
      "target": "body",
      "value": "绿色表示 y = x，红色表示 y = 4 − x。\n在 x = 2 时，两个函数值都等于 2。"
    },
    {
      "action": "replace_image",
      "target": "image",
      "path": "assets/meet.png",
      "fit": "contain"
    },
    {
      "action": "bold_text",
      "target": "body",
      "value": "x = 2"
    }
  ]
}
```

以上为简化的内部指令示例，省略了其他文字和备注。

**这份转换后的 JSON 仅用于程序内部传递，无需额外入库，也不需要模型参与。**

### 2. 导出工具

计划沿用之前调研选定的 `pptx-automizer`，由我们编写一层调用程序。

第一版需要实现以下能力。

| 操作 | 具体要求 |
|---|---|
| 样板复制 | 支持任意顺序、重复使用同一张样板 |
| 文字替换 | 保留原有字体、字号、颜色、对齐方式 |
| 图片替换 | 支持完整显示 `contain` 和铺满裁切 `cover` |
| 表格替换 | 保留原生表格及其样式 |
| 局部强调 | 支持指定短语加粗 |
| 讲者备注 | 写入每页对应的备注 |
| 文件生成 | 输出完整且可编辑的 `.pptx` |

其中，**文字样式保留、图片裁切、局部加粗、讲者备注**是我认为需要优先进行技术验证的部分。

### 3. 渲染工具

这个模块建议第二阶段直接完成，因为我们最关注的就是视觉质量。

```text
成品 PPTX
    ↓
LibreOffice
    ↓
PDF
    ↓
逐页 PNG 预览图
```

这样每次生成后都能直接查看页面效果，也能为后续成品审校 Agent 提供输入。

LibreOffice 预览与 PowerPoint 的实际显示可能存在差异，因此最终还需要在 PowerPoint 中抽查。

## 三、第二阶段目录规划

在现有工程基础上增加以下内容。

```text
pptx-workbench/
├── src/
│   ├── agents/                  # 已有
│   ├── llm/                     # 已有
│   ├── storage/                 # 已有
│   ├── tools/                   # 已有
│   │
│   ├── exporter/                # 新增
│   │   ├── adapter.py           # 导出适配器
│   │   ├── export.py            # 导出流程入口
│   │   ├── render.py            # 成品渲染
│   │   └── automizer.js         # PPTX 原生操作
│   │
│   └── main.py
│
├── package.json                 # Node.js 依赖
├── pyproject.toml
├── tests/
│   └── test_exporter.py         # 导出测试
│
└── outputs/
    └── <run_id>/
        ├── model.json           # 已有
        ├── content.json         # 已有
        ├── manifest.json        # 已有
        ├── design.json          # 已有
        ├── production.json      # 已有
        ├── presentation.pptx    # 新增
        └── previews/            # 新增
            ├── 01.png
            ├── 02.png
            └── ...
```

仍然以 Python 作为整个工程的主程序，Node.js 仅负责 PPTX 文件操作。

## 四、建议的开发顺序

我建议将第二阶段再拆成三个小步骤。

### 2.1 单页技术验证

直接复用目前已经生成的页面制作稿，挑选具有代表性的页面。

| 测试页面 | 验证重点 |
|---|---|
| 物理第 12 页 | 双栏文字、局部强调 |
| 数学第 14 页 | 函数图像完整显示 |
| 生物第 20 页 | 照片裁切与构图 |
| 物理第 10 页 | 原生表格替换 |
| 语文第 15 页 | 长文本换行与排版 |

优先确认导出工具能否满足我们的要求，降低后续返工成本。

### 2.2 完整课件导出

- 接入第一阶段的运行结果。
- 实现完整导出适配器。
- 支持多页组合、样板重复使用。
- 使用现有四套课程生成四份 PPTX。
- 支持直接指定历史 `run_id` 重新导出，无需重新调用模型。

### 2.3 成品渲染与验证

- 自动生成逐页预览。
- 检查文字溢出、图片变形、样式丢失、示例内容残留。
- 检查 PowerPoint 原生可编辑性。
- 记录实际生成效果及发现的问题。

## 五、第二阶段的验收标准

- [ ] 第一阶段的页面制作稿能够直接用于导出。
- [ ] 三套主题包均支持导出。
- [ ] 四套课程、78 页内容能够完整生成。
- [ ] 文字、图片、表格保持原生可编辑。
- [ ] 局部强调和讲者备注正确写入。
- [ ] 样板原有视觉风格得到保留。
- [ ] 每份成品均可生成逐页预览图。
- [ ] 支持独立重复导出，无需调用大模型。

---

**我认为第二阶段最重要的一条设计原则是让导出过程完全独立于 Agent。**

同一份页面制作稿可以反复导出、调试、渲染。这样后续发现页面效果不好时，我们就能清晰地区分问题究竟来自样板、页面设计 Agent、页面制作 Agent，还是导出工具。

至于自动选主题、成品审校 Agent、自动返修、完整评测体系，都继续后置。
