import posixpath
import re
from collections import Counter
from hashlib import sha256
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

from lxml.etree import XMLSyntaxError

from template_build.extract import extract


def _issue(code, problem, name=None, status="blocked"):
    return dict(status=status, code=code, object_name=name, problem=problem)


def _relations(archive):
    notes = {}
    unused = {p for p in archive.namelist() if p.startswith("ppt/media/") and not p.endswith("/")}
    for path in archive.namelist():
        if not path.endswith(".rels"):
            continue
        folder = posixpath.dirname(posixpath.dirname(path))
        owner = posixpath.join(folder, posixpath.basename(path)[:-5])
        if owner and owner not in archive.NameToInfo:
            raise ValueError(f"关系表缺少所属部件 {owner}")
        for rel in ET.fromstring(archive.read(path)):
            if rel.get("TargetMode") == "External":
                continue
            target = unquote(rel.get("Target", "").split("#")[0])
            target = posixpath.normpath(posixpath.join(folder, target)).lstrip("/")
            if target not in archive.NameToInfo:
                raise ValueError(f"{owner} 的内部引用失效 {target}")
            unused.discard(target)
            if rel.get("Type", "").endswith("/notesSlide"):
                notes[owner] = target
    return notes, unused


def _stable(value, archive):
    if isinstance(value, list):
        return [_stable(item, archive) for item in value]
    if isinstance(value, dict):
        return {key: sha256(archive.read(v)).digest() if key == "media" and v else _stable(v, archive)
                for key, v in value.items() if key not in ("id", "group_path")}
    return value


def _text_problem(original, actual, text, phrase=None):
    if actual["text"] != text.replace("\r\n", "\n"):
        return "text", "文字或分段与试填内容不符"
    first = original["paragraphs"][0]
    base = first["runs"][0]
    for paragraph in actual["paragraphs"]:
        runs = paragraph["runs"]
        if paragraph["alignment"] != first["alignment"] or any(
                run.get(k) != base.get(k) for run in runs for k in ("font_size", "fonts", "color")):
            return "font", "字号、字体、颜色或对齐方式改变"
        line = "".join(r["text"] for r in runs)
        bold = [bool(base["bold"])] * len(line)
        if phrase:
            for match in re.finditer(re.escape(phrase), line):
                bold[match.start():match.end()] = [True] * len(phrase)
        if bold != [bool(r.get("bold")) for r in runs for _ in r["text"]]:
            return "bold", "加粗范围与试填要求不符"


def _check_table(old, new, rows):
    if [[c["text"] for c in row] for row in new["cells"]] != rows or new["columns"] != old["columns"]:
        return "table", "表格行列或单元格内容与试填要求不符"
    for before, after in zip(old["cells"], new["cells"]):
        for a, b in zip(before, after):
            if b["merge"] or a["fill"] != b["fill"] or _text_problem(a, b, b["text"]):
                return "table_style", "表格单元格合并状态或样式改变"


def _check_image(old, new, image, archive):
    if not new["media"] or archive.read(new["media"]) != Path(image["path"]).read_bytes():
        return "image", "图片缺失或与试填素材不符"
    x, y, w, h = old["position_pt"]
    ratio = image["width"] / image["height"] / (w / h)
    loss = 1 - min(ratio, 1 / ratio)
    dx, dy = (0, loss / 2) if ratio > 1 else (loss / 2, 0)
    if image["fit"] == "contain":
        x, y, w, h = x + w * dx, y + h * dy, w * (1 - 2 * dx), h * (1 - 2 * dy)
        dx = dy = 0
    else:
        dx, dy = dy, dx
    if (any(abs(a - b) > 0.01 for a, b in zip((x, y, w, h), new["position_pt"]))
            or any(abs(a - b) > 0.00002 for a, b in zip((dx, dy, dx, dy), new["crop"]))):
        return "image_fit", "图框缩放、居中位置或裁切范围与预期不符"


def _check_page(old, new, page, original, archive, notes):
    issues = []
    key = notes.get(new["part"])
    body = ET.fromstring(archive.read(key)).find(".//{*}ph[@type='body']/../../../{*}txBody") if key else None
    if body is None or ["".join(t.text or "" for t in p.findall(".//{*}t"))
                        for p in body.findall("{*}p")] != page["speaker_notes"].replace("\r\n", "\n").split("\n"):
        issues.append(_issue("notes", "讲者备注缺失或仍有旧内容"))
    if _stable(old["background"], original) != _stable(new["background"], archive):
        issues.append(_issue("background", "页面背景发生改变"))
    names = [obj["name"] for obj in new["elements"]]
    if names != [obj["name"] for obj in old["elements"]]:
        return issues + [_issue("objects", "页内对象增减、名称或层叠顺序改变")]
    types = {name: kind for field, kind in (("texts", "text"), ("tables", "table"), ("images", "image"))
             for name in page[field]}
    counts = Counter(names)
    for name in types:
        if counts[name] != 1:
            issues.append(_issue("binding", "替换对象缺失或不唯一", name))
    for before, after in zip(old["elements"], new["elements"]):
        name = before["name"]
        if name not in types:
            if _stable(before, original) != _stable(after, archive):
                issues.append(_issue("fixed", "固定对象的内容、样式或位置改变", name))
            continue
        kind = types[name]
        if after["type"] != kind or before["type"] != kind or not after["position_pt"]:
            issues.append(_issue("type", "原生对象类型或位置不符，无法确认可编辑性", name))
            continue
        if (kind != "image" and before["position_pt"] != after["position_pt"]) or any(
                before.get(k) != after.get(k) for k in ("rotation", "geometry", "fill", "line", "margins_pt")):
            issues.append(_issue("layout", "原生对象位置或样式改变", name))
        if kind == "text":
            error = _text_problem(before, after, page["texts"][name], page["bold"].get(name))
        elif kind == "table":
            error = _check_table(before, after, page["tables"][name])
        else:
            error = _check_image(before, after, page["images"][name], archive)
            if not error and before["media"] and original.read(before["media"]) == archive.read(after["media"]):
                issues.append(_issue("same_image", "试填图与原图相同，请换用独立素材复测", name, "review"))
        if error:
            issues.append(_issue(*error, name))
    return issues


def check_native(source: Path, deck: Path, pages: list[dict]) -> list[list[dict]]:
    """按演示文稿实际页序回查替换目标，固定对象与原页比较，位图沿关系取真实字节。"""
    try:
        with ZipFile(source) as original, ZipFile(deck) as archive:
            notes, unused = _relations(archive)
            before, after = extract(source), extract(deck)
            if len(after["slides"]) != len(pages) or before["size_pt"] != after["size_pt"]:
                raise ValueError("试填页数或页面尺寸不符")
            results = []
            for new, page in zip(after["slides"], pages):
                old = before["slides"][page["source_slide"] - 1]
                issues = _check_page(old, new, page, original, archive, notes)
                for layer in ("layout", "master"):
                    prior = before["layers"][old[layer]]["elements"]
                    current = after["layers"][new[layer]]["elements"]
                    if _stable(prior, original) != _stable(current, archive):
                        issues.append(_issue("layer", "母版或版式对象发生变化", status="review"))
                results.append(issues)
            if unused:
                results[0].append(_issue("unused_media", f"文件含 {len(unused)} 项未引用媒体，发布前核实清理",
                                         status="review"))
            return results
    except (BadZipFile, ET.ParseError, XMLSyntaxError, ValueError, KeyError, IndexError) as exc:
        return [[_issue("package", f"PPTX 结构或内部引用异常，{exc}")] for _ in pages]
