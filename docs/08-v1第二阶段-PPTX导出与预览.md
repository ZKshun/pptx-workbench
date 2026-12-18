# v1 第二阶段 · 从页面制作稿到可编辑 PPTX 与逐页预览

> [项目文档](https://github.com/ZKshun/pptx-workbench/blob/v1/lxs-2026-12-14/docs/08-v1%E7%AC%AC%E4%BA%8C%E9%98%B6%E6%AE%B5-PPTX%E5%AF%BC%E5%87%BA%E4%B8%8E%E9%A2%84%E8%A7%88.md) · [GitHub Issue #7](https://github.com/ZKshun/pptx-workbench/issues/7) · 2026-12-17
>
> 第二阶段已获确认并实现。前五节保留初步规划及验收清单，第六节记录实际接口、复测与未完成项。承接[第一阶段开发记录](https://github.com/ZKshun/pptx-workbench/issues/4)，导出库的选择见[导出引擎选型 · Issue #8](https://github.com/ZKshun/pptx-workbench/issues/8)。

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
│   │   └── export.py            # 导出流程入口
│   │
│   └── main.py
│
├── shared/
│   ├── render.py                # v2 第一阶段迁入，与样板库共用
│   ├── exporter.py              # v2 第三阶段共享单页映射与写入
│   └── automizer.js             # PPTX 原生操作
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

- [x] 第一阶段的页面制作稿能够直接用于导出。
- [x] 三套主题包均支持导出。
- [x] 四套课程、78 页内容能够完整生成。
- [x] 文字、图片、表格保持原生可编辑。
- [x] 局部强调和讲者备注正确写入。
- [x] 样板原有视觉风格得到保留。
- [x] 每份成品均可生成逐页预览图。
- [x] 支持独立重复导出，无需调用大模型。

---

**我认为第二阶段最重要的一条设计原则是让导出过程完全独立于 Agent。**

同一份页面制作稿可以反复导出、调试、渲染。这样后续发现页面效果不好时，我们就能清晰地区分问题究竟来自样板、页面设计 Agent、页面制作 Agent，还是导出工具。

至于自动选主题、成品审校 Agent、自动返修、完整评测体系，都继续后置。

## 六、实际交付与复测（2026-12-17）

开发分支 `v1/lxs-2026-12-14`。第二阶段复用第一阶段的制作稿、指定主题和课程素材，不执行 Agent、不读取模型密钥、不改写历史稿。两阶段可以分别运行。命令从仓库根目录执行。

### 运行方法

使用 Python 3.11+、Node.js 和带 Compose 的 Docker。实测 Node.js 22、pptx-automizer 0.9.4、容器内 LibreOffice 26.8 和宿主机 pypdfium2 5.13。离线测试无需启动服务。导出课件或生成主题包预览前启动 Docker，宿主机无需安装 LibreOffice。

```powershell
python -m pip install .
npm ci --ignore-scripts
python -m unittest discover -s tests -v
docker compose up -d --build --wait libreoffice
python -m src.exporter.export --run-id "<run_id>"
```

替换 `<run_id>` 为本机 `outputs/` 下已有的运行目录名。新检出仓库没有历史快照，可以先按[第一阶段说明](https://github.com/ZKshun/pptx-workbench/issues/4)生成一次，或直接运行离线测试。不可只拷贝 `production.json`。交付文件为同目录下的 `presentation.pptx` 和 `previews/01.png` 等逐页预览。重新导出成功会替换这两项，人工改稿要另存。

### 管理 LibreOffice 服务

`compose.yaml` 使用 `docker/libreoffice/` 构建本地镜像 `pptx-workbench-libreoffice:local`。Dockerfile 按摘要固定 Gotenberg 9 的 LibreOffice 镜像，并加入简体中文字体映射。首次构建可能需要下载基础镜像。服务已运行时可以直接导出多份课件。

| 操作 | 在项目根目录执行 |
|---|---|
| 首次启动或更新镜像 | `docker compose up -d --build --wait libreoffice` |
| 查看状态 | `docker compose ps libreoffice`，就绪时显示 `healthy` |
| 排查启动或转换错误 | `docker compose logs --tail 50 libreoffice` |
| 停止服务 | `docker compose stop libreoffice` |
| 再次启动 | `docker compose up -d --wait libreoffice` |

服务只向本机发布 `127.0.0.1:3090`。两个预览入口都向 [Gotenberg 转换接口](https://gotenberg.dev/docs/libreoffice/convert) 提交一份 PPTX，直接读取返回的 PDF。容器不挂载项目目录。若 [健康检查](http://127.0.0.1:3090/health) 无响应，先确认 Docker 已启动，检查端口占用和服务日志。程序不会调用宿主机的 LibreOffice。

### 实际代码与原规划的对应关系

| 文件 | 行为 |
|---|---|
| `src/exporter/adapter.py` | 读取同次运行的 model、content、manifest、production 四份快照，核对课程、主题、页序、修订、槽位及文件指纹。以清单中的原生对象名为键，解析课程原图、尺寸、适配方式和替代文字。 |
| `src/exporter/export.py` | 调用共享导出，渲染通过后发布文件，生成或渲染失败保留上一份成品。 |
| `shared/exporter.py` | 按对象名生成单页请求。每份课件启动一次 Node 子进程，通过标准输入传递 UTF-8 JSON。 |
| `shared/automizer.js` | 按制作稿顺序复制样板，保留可编辑文字、表格与图形。处理局部加粗、中文断行、两种图片适配、备注、页码和旧样板引用。 |
| `shared/render.py` | 调用容器转换 PPTX，在内存中读取 PDF，核对页数后由 pypdfium2 生成 1600 × 900 的课件预览。 |
| `.agents/skills/create-pptx-theme/scripts/render_previews.py` | 复用同一转换函数，生成 960 × 540 的样板预览和整套审阅图。 |

上文 `operations` 是原规划示意。实际内部请求用 `template`、`title` 和 `pages` 表示整课。每页用 `page_id`、`source_slide`、`texts`、`images`、`tables`、`bold`、`speaker_notes` 表示。无需再存一份稿件。版本或文件指纹不匹配时停止，恢复原版本课程与主题包后可复测。

### 初次验收结果（宿主机 LibreOffice）

复用第一阶段现有的四份 DeepSeek 制作稿，课程为 1.1 版，主题为学术理性 1.3 版。重复运行相同编号完成四份导出，未调用模型。

| 课程 | 页数 | 本次重点检查 |
|---|---:|---|
| 汽化和液化 | 20 | 第 10 页表格保留真实单元格，第 12 页两栏强调各自的短语。 |
| 一次函数的图象与性质 | 18 | 第 10 页保留主公式，第 14 页坐标、刻度和交点完整。 |
| 绿色植物的光合作用 | 22 | 第 3、5、11、20 页复用同一样板，图片与备注相互独立。第 9、18 页的表格移除了第 6 行示例数据。 |
| 春 | 18 | 第 15 页保留两段正文和原始备注，核查长文、标点及实际换行。 |

- **内容与结构**　78 页逐一核对了 336 个文本槽、24 个图片槽、4 张表格和 78 页备注。32 页共 48 处短语加粗。四份 PPTX 以原样板为基线通过 OOXML 结构与关系检查，未发现示例图片混入。
- **查看与编辑**　检查了 78 张成品预览。在 WPS 演示中用四份副本分别修改标题、备注、图片位置和已有的表格单元格，保存重开通过。修正中文行末标点后，按 2 pt 容差检查四份课件，未发现文本框或页面边界告警。
- **PowerPoint**　Microsoft PowerPoint 16.0 完成 10 页技术样例的打开、原生编辑、保存和重开。复测四份整课时遇到本机 Office 授权提示，整课的 PowerPoint 兼容性仍待验证。
- **离线回归**　25 项自动化测试通过。用合成数据在三套主题中逐一试填 72 张样板，覆盖倒序、重复复制和替换。另用首选候选与课程原稿生成 4 门课 × 3 个主题共 12 份文件，逐项核对 234 页次的文字、图片、表格、备注和文件引用。后者覆盖 50 张不同样板，其他两个主题未实测模型选版。

### Docker 迁移复测（2026-12-17）

- 容器健康检查通过。用四份运行快照的副本重新导出 78 页，逐页核对 PNG 尺寸。对照 PPTX 文本框与表格，按页统计 PDF 中的字符，忽略空白并统一字符形式后未发现缺字。按 2 pt 容差检查字符坐标，未发现越出页面的文字。
- 使用主题包副本生成 3 套共 72 张样板预览和 3 张审阅图，逐一核对预览文件与尺寸。保留原有基准数据和历史成品。
- 25 项离线测试通过。另实测停止服务后重新导出，程序提示启动命令，原有文件内容保持不变。重启服务后健康检查通过。接口和配置参考 [Gotenberg 转换说明](https://gotenberg.dev/docs/libreoffice/convert)与[服务配置](https://gotenberg.dev/docs/configuration)，核查于 2026-12-17。

### 已知限制

- 容器用 Noto Sans CJK SC 和 Noto Serif CJK SC 替代部分 Windows 字体，PPTX 仍保留样板原字体。预览换行可能与 PowerPoint 不同，字符检查无法判断所有遮挡和排版问题。

- `cover` 采用等比居中裁切。生物第 16 页幼叶上缘被裁，物理第 13 页右图液面接近上缘。双图槽过宽时仍可能损失局部信息。后续选版或样板调整可比较更高的图槽与完整显示效果。
- 对部分接近一行宽度的中文短句，保留字号并小幅收紧字距。个别末行仍偏短，例如语文第 16 页。不同设备的字体和换行可能有差异。
- 当前支持三套基准主题使用的普通文字框、图片、表格及带正文占位符的备注页。公式沿用制作稿中的可编辑文字。未验证动画、复杂母版及任意外来课件，未加入自动审校和返修。
