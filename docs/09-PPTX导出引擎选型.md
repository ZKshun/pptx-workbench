# PPTX 导出引擎选型 · python-pptx 与 pptx-automizer

> [项目文档](https://github.com/ZKshun/pptx-workbench/blob/v1/lxs-2026-12-14/docs/09-PPTX%E5%AF%BC%E5%87%BA%E5%BC%95%E6%93%8E%E9%80%89%E5%9E%8B.md) · [GitHub Issue #8](https://github.com/ZKshun/pptx-workbench/issues/8) · 2026-12-17
>
> 对应 [v1 第二阶段开发记录 · Issue #7](https://github.com/ZKshun/pptx-workbench/issues/7)。已采用 pptx-automizer 0.9.4。前四节保留原始选型依据，第五节记录项目实测，未运行双引擎同稿对照。

## 一、建议

**优先验证 pptx-automizer。** Python 继续负责读取运行记录、检查版本和解析槽位。每份课件由 Python 启动一次 Node.js 子进程，交给 pptx-automizer 复制样板并修改原生对象。无需常驻服务，第一版只维护一个导出引擎。

决定选型的关键是能否反复复制同一张完整样板，并为每个副本独立写入文字、图片、表格和讲者备注。使用纯 Python 能简化部署，代价是项目需要自行维护整页复制和资源关联。

## 二、第一阶段的实际需求

2026-12-17 复核了[第一阶段](https://github.com/ZKshun/pptx-workbench/issues/4)四份页面制作稿。课程均为 1.1 版，主题均为学术理性 1.3 版。每门课内，同一样板第一次使用之后的每次复用计一次。

| 课程 | 页数 | 课内不同样板数 | 重复使用次数 |
|---|---:|---:|---:|
| 生物 | 22 | 13 | 9 |
| 物理 | 20 | 12 | 8 |
| 数学 | 18 | 13 | 5 |
| 语文 | 18 | 13 | 5 |
| 逐课加总 | 78 | 51 | 27 |

51 是四门课各自去重后的数量之和。整套学术理性主题包共 24 张样板。生物第 3、5、11、20 页都选用了模板第 9 页 `photo-left`，需要保证修改任意一页的配图或备注都不会影响另外三页。

四份制作稿另有 24 个图片绑定（4 个完整显示、20 个铺满裁切）、4 张表格、32 页局部强调和 78 页讲者备注。这些是输入数据统计，导出效果待实测。

## 三、两种方案对比

下表依据两库公开文档及源码整理，核查日期为 2026-12-17。

| 比较项 | python-pptx | pptx-automizer |
|---|---|---|
| 工程集成 | 沿用 Python，部署较简单 | 增加 Node.js 运行时和依赖管理 |
| 从零创建幻灯片 | 直接创建页面、文字、图片和表格 | 需要动态新建对象时可配合 PptxGenJS |
| 复制已有样板 | 公开的 `add_slide` 按版式新建页面，完整复制需自行处理对象和资源关系 | `addSlide` 可以指定来源文件和样板页，按制作稿顺序反复加入 |
| 定位对象 | 遍历页面对象，按名称匹配 | `modifyElement` 支持按对象名定位，可用清单中的 `object_name` |
| 文字与局部强调 | 可操作段落和文字片段 | 支持分段及局部样式，两种方案都需检查样式继承与中文换行 |
| 图片替换 | 可添加和裁切图片，需处理已有对象的替换及适配 | 提供图片替换和 `cover` 裁切接口，`contain` 完整显示需验证 |
| 原生表格 | 可按单元格写入 | 可填充现有表格，须核对行列和原样式 |
| 讲者备注 | 可通过 `notes_text_frame` 直接写入 | 源码有备注复制逻辑，仍需验证如何将每页备注替换为制作稿内容 |
| 特殊模板 | 自行复制时需要维护底层 XML 和对象关系 | 动画、带复杂内容的版式存在限制，后续入库要另行试填 |

- Python 方案见 [Slides 接口](https://python-pptx.readthedocs.io/en/latest/api/slides.html)、[完整复制幻灯片的功能讨论](https://github.com/scanny/python-pptx/issues/132)、[形状与图片](https://python-pptx.readthedocs.io/en/latest/api/shapes.html)和[讲者备注](https://python-pptx.readthedocs.io/en/latest/user/notes.html)。
- Node.js 方案见 [样板导入](https://singerla.github.io/pptx-automizer/concepts)、[对象选择](https://singerla.github.io/pptx-automizer/selectors)、[文本](https://singerla.github.io/pptx-automizer/text)、[图片](https://singerla.github.io/pptx-automizer/images)、[表格](https://singerla.github.io/pptx-automizer/tables)、[备注复制源码](https://github.com/singerla/pptx-automizer/blob/main/src/classes/slide.ts)和[已知限制](https://singerla.github.io/pptx-automizer/limitations)。

## 四、如何确定最终选型

先用原始制作稿做最小验证，保留模板和输入快照。两种方案使用同一套验收条件。

| 验证材料 | 通过条件 |
|---|---|
| 生物第 3、5、11、20 页 | 重复复制同一张样板，四页图文、备注各自正确，固定装饰和字体保留 |
| 数学第 14 页、生物第 20 页 | 函数坐标与交点完整，照片比例正常且幼叶、茎和土壤交界仍可见 |
| 物理第 12 页、语文第 15 页 | 仅目标短语加粗，长文无截断，原生文本框可编辑 |
| 物理第 10 页 | 表格仍可逐格编辑，数据、行列、样式与预期相符 |

用渲染图检查视觉效果，再在 PowerPoint 中抽查打开、编辑和保存。若 pptx-automizer 通过以上验证，就采用该方案并锁定实测版本。若关键能力需要大量自定义 XML 或出现无法解决的保真问题，再用相同样例验证 python-pptx，比较额外代码量、部署成本和成品质量后决定。

## 五、选型结果（2026-12-17）

**采用 Python 适配器和 Node.js 子进程，锁定 pptx-automizer 0.9.4。** 此版本已能完成现有主题包的全部必需操作，保留单一导出引擎。选型依据是当前样板的实际兼容性，尚无证据比较两个库的速度或最终视觉质量。

| 实测发现 | 处理方式 |
|---|---|
| 同一原生样板可连续复制，但仅复制备注无法得到每页新讲稿 | 在副本的备注正文框写入该页讲稿，同步更新页码。 |
| 原样板的图片裁切会影响替换结果 | 取消原始裁切，依据新图与图槽宽高比重新计算，保留原图字节及图片对象。 |
| 样表数据行数少于模板 | 删除多余示例行，按实际行数重新分配原表高度。 |
| 内置清理后仍可能遗留旧备注、关系文件和失效图片引用 | 在输出包中清理原样板残留，更新文档属性与内容类型，使用关系目标检查回归。 |

Microsoft PowerPoint 16.0 通过了 10 页技术样例的原生编辑与重开。四份整课通过了结构检查、LibreOffice 渲染与 WPS 编辑重开，完整 PowerPoint 复测受本机授权提示阻塞。详见[第二阶段验收记录](https://github.com/ZKshun/pptx-workbench/issues/7)。
