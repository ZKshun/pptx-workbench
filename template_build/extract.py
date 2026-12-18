from collections import Counter
from pathlib import Path

from pptx import Presentation
from pptx.oxml.ns import qn


def _pt(emu):
    return round(float(emu) / 12700, 3)


def _color(node):
    if node is not None and len(node):
        color = node[0]
        return {"type": color.tag.split("}")[-1], "value": color.get("val")}


def _media(fill, part, warn):
    blip = fill.find("{*}blip") if fill is not None else None
    rid = blip.get(qn("r:embed")) if blip is not None else None
    if rid and rid in part.rels and not part.rels[rid].is_external:
        return str(part.related_part(rid).partname).lstrip("/")
    warn("图片未内嵌或引用缺失")


def _paint(node, part, warn):
    if node is not None:
        for child in node:
            kind = child.tag.split("}")[-1]
            if kind == "blipFill":
                return {"type": kind, "media": _media(child, part, warn)}
            if kind.endswith("Fill"):
                return {"type": kind, "color": _color(child) if kind == "solidFill" else None}


def _run(run):
    props = run.find("{*}rPr")
    attrs = {} if props is None else props.attrib
    return {
        "text": run.findtext("{*}t", ""),
        "font_size": int(attrs["sz"]) / 100 if "sz" in attrs else None,
        "bold": attrs["b"] in ("1", "true") if "b" in attrs else None,
        "fonts": {font.tag.split("}")[-1]: font.get("typeface")
                  for font in run.findall("{*}rPr/*") if "typeface" in font.attrib},
        "color": _color(run.find("{*}rPr/{*}solidFill")),
    }


def _text(body):
    paragraphs = []
    for p in body.findall("{*}p"):
        props = p.find("{*}pPr")
        runs = []
        for child in p:
            if child.tag == qn("a:br"):
                runs.append({"text": "\v"})
            elif child.tag in (qn("a:r"), qn("a:fld")):
                runs.append(_run(child))
            elif child.tag == "{http://schemas.microsoft.com/office/drawing/2010/main}m":
                for formula in child.findall(".//{*}oMath"):
                    tokens = [part.text or "" for part in formula.findall(".//{*}t")]
                    runs.append({"text": "[公式]", "math_tokens": tokens})
        paragraphs.append({"alignment": props.get("algn") if props is not None else None, "runs": runs})
    first = body.find("{*}p")
    base = first.find("{*}r") if first is not None else None
    style = base.find("{*}rPr") if base is not None else None
    size = int(style.get("sz")) / 100 if style is not None and "sz" in style.attrib else None
    return {"text": "\n".join("".join(r["text"] for r in p["runs"]) for p in paragraphs),
            "paragraphs": paragraphs, "font_size": size,
            "font_size_source": "first_run" if size is not None else "inherited_or_unset",
            "has_first_run": base is not None}


def _cell(cell, part, warn):
    body = cell.find("{*}txBody")
    data = _text(body) if body is not None else {"text": ""}
    data["fill"] = _paint(cell.find("{*}tcPr"), part, warn)
    data["merge"] = {k: v for k, v in cell.attrib.items() if k in ("gridSpan", "rowSpan", "hMerge", "vMerge")}
    return data


def _image(shape, obj, warn):
    obj["media"] = _media(shape.element.find("{*}blipFill"), shape.part, warn)
    crop = shape.element.find("{*}blipFill/{*}srcRect")
    obj["crop"] = [crop.l, crop.t, crop.r, crop.b] if crop is not None else [0, 0, 0, 0]
    box = obj["position_pt"]
    if box and box[3]:
        obj["aspect_ratio"] = round(box[2] / box[3], 6)


def _child_transform(group, parent):
    """组合的 chOff、chExt 描述子坐标系，嵌套时逐级换算到页面。"""
    xf = group.element.find("{*}grpSpPr/{*}xfrm")
    if xf is None or parent is None or group.rotation or xf.flipH or xf.flipV:
        return None
    if (xf.chOff is None or xf.chExt is None or not xf.chExt.cx or not xf.chExt.cy
            or xf.ext is None or xf.off is None):
        return None
    x, y, sx, sy = parent
    kx, ky = sx * group.width / xf.chExt.cx, sy * group.height / xf.chExt.cy
    return (x + sx * group.left - kx * xf.chOff.x, y + sy * group.top - ky * xf.chOff.y, kx, ky)


def _position(shape, transform, obj, warn):
    coords = shape.left, shape.top, shape.width, shape.height
    if None in coords:
        warn("缺少明确的对象坐标")
        return None
    if transform is None:
        obj["group_position_pt"] = [_pt(n) for n in coords]
        return None
    x, y, sx, sy = transform
    left, top, width, height = coords
    return [_pt(x + sx * left), _pt(y + sy * top), _pt(width * sx), _pt(height * sy)]


def _describe(shape, obj, warn):
    node = shape.element
    props = node.find("{*}spPr")
    if props is not None:
        geometry = props.find("{*}prstGeom")
        line = props.find("{*}ln")
        obj["geometry"] = geometry.get("prst") if geometry is not None else None
        obj["fill"] = _paint(props, shape.part, warn)
        if line is not None:
            obj["line"] = {"width_pt": _pt(line.get("w")) if "w" in line.attrib else None, "fill": _paint(line, shape.part, warn)}
    body = node.find("{*}txBody")
    if node.tag == qn("p:pic"):
        obj["type"] = "image"
        _image(shape, obj, warn)
    elif shape.has_table:
        table = node.find(".//{*}tbl")
        cells = [[_cell(c, shape.part, warn) for c in row.findall("{*}tc")] for row in table.findall("{*}tr")]
        obj.update(type="table", rows=len(cells), columns=len(table.findall("{*}tblGrid/{*}gridCol")), cells=cells)
    elif body is not None and (shape.text or shape.is_placeholder or node.find(".//{*}oMath") is not None
                               or node.find(".//{*}cNvSpPr[@txBox='1']") is not None):
        obj.update(type="text", **_text(body))
        margins = body.find("{*}bodyPr")
        obj["margins_pt"] = {key: _pt(value) for key, value in margins.attrib.items()
                             if key in ("lIns", "tIns", "rIns", "bIns")} if margins is not None else {}
        if not obj["has_first_run"]:
            warn("首段缺少文字片段")
        elif obj["font_size"] is None:
            warn("首个文字片段未显式设置字号")
    elif node.tag == qn("p:graphicFrame"):
        obj["type"] = "unknown"
    if node.find(".//{*}oMath") is not None:
        warn("含原生公式，预览可能缺失，请对照原稿复核")
        if obj["type"] != "table":
            obj["type"] = "formula"
        return
    for tag, kind in (("chart", "chart"), ("relIds", "smartart"),
                      ("videoFile", "video"), ("audioFile", "audio"), ("oleObj", "ole")):
        if node.find(f".//{{*}}{tag}") is not None:
            obj["type"] = kind
            break
    if obj["type"] not in {"text", "shape", "image", "table"}:
        warn(f"复杂对象 {obj['type']}，需复核")


def _elements(shapes, warnings, path=(), transform=(0, 0, 1, 1)):
    """按原生层叠顺序遍历，保留 python-pptx 未展开的复杂对象。"""
    elements = []
    known = {shape.element: shape for shape in shapes}
    ids = set()
    for node in shapes._spTree:
        if node.tag in (qn("p:nvGrpSpPr"), qn("p:grpSpPr"), qn("p:extLst")):
            continue
        shape = known.get(node)
        props = node.find(".//{*}cNvPr")
        num = int(props.get("id")) if props is not None else None
        name = props.get("name", "") if props is not None else ""
        if num is not None and num in ids:
            raise ValueError(f"同级对象 ID 重复 {path + (num,)}")
        ids.add(num)
        obj = {"id": num, "name": name, "type": "shape", "group_path": list(path),
               "z_order": len(elements), "position_pt": None}
        elements.append(obj)

        def warn(message):
            warnings.append(f"{name} (ID {num}) {message}")

        if shape is None:
            obj["type"] = "formula" if node.find(".//{*}oMath") is not None else "unknown"
            obj["xml_tag"] = node.tag.split("}")[-1]
            warn(f"复杂对象 {obj['type']}，需复核")
            continue
        obj["position_pt"] = _position(shape, transform, obj, warn)
        obj["rotation"] = shape.rotation
        if shape.is_placeholder:
            obj["placeholder"] = dict(node.find(".//{*}ph").attrib)
        if node.tag == qn("p:grpSp"):
            mapping = _child_transform(shape, transform)
            warn("组合内对象需要复核" if mapping else "组合变换复杂，保留组内坐标")
            obj["type"] = "group"
            obj["children"] = _elements(shape.shapes, warnings, path + (num,), mapping)
        else:
            _describe(shape, obj, warn)
    for name, count in Counter(e["name"] for e in elements).items():
        if not name or count > 1:
            warnings.append(f"对象名称缺失或重复 {name!r}，共 {count} 个")
    return elements


def _part(page):
    return str(page.part.partname).lstrip("/")


def _page(slide, number, layers):
    layout = slide.slide_layout
    master = layout.slide_master
    for layer in (layout, master):
        key = _part(layer)
        if key not in layers:
            warnings = []
            layers[key] = {"elements": _elements(layer.shapes, warnings), "warnings": warnings}

    warnings = []
    background = {}
    for origin, layer in (("slide", slide), ("layout", layout), ("master", master)):
        bg = layer.element.find("{*}cSld/{*}bg")
        if bg is not None:
            background = {"source": origin, "fill": _paint(bg.find("{*}bgPr"), layer.part, warnings.append),
                          "reference": _color(bg.find("{*}bgRef"))}
            break

    elements = _elements(slide.shapes, warnings)
    has_notes = slide.has_notes_slide and slide.notes_slide.element.find(
        ".//{*}sp/{*}nvSpPr/{*}nvPr/{*}ph[@type='body']") is not None
    if not has_notes:
        warnings.append("缺少讲者备注正文框")
    has_animation = slide.element.find("{*}timing") is not None
    if has_animation:
        warnings.append("包含动画时间轴，需复核")
    return {"slide_number": number, "part": _part(slide),
            "hidden": slide.element.get("show") in ("0", "false"),
            "preview": f"previews/{number:02d}.png", "layout": _part(layout), "master": _part(master),
            "background": background, "has_notes_body": has_notes, "has_animation": has_animation,
            "elements": elements, "warnings": warnings}


def extract(path: Path) -> dict:
    """按关系表取原始部件，避免 Presentation.slides 在读取时按页码重命名。"""
    deck = Presentation(path)
    slides, layers = [], {}
    order = deck._element.sldIdLst
    if order is None or not len(order):
        raise ValueError("课件没有可解析的页面")
    for number, ref in enumerate(order, 1):
        slide = deck.part.related_part(ref.rId).slide
        try:
            slides.append(_page(slide, number, layers))
        except ValueError as exc:
            raise ValueError(f"第 {number} 页 {exc}") from exc
    if len({s["part"] for s in slides}) != len(slides):
        raise ValueError("页序表存在重复的幻灯片引用")
    return {"schema_version": 1, "size_pt": [_pt(deck.slide_width), _pt(deck.slide_height)],
            "slides": slides, "layers": layers}
