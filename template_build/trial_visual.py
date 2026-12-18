from collections import Counter
from contextlib import closing
from unicodedata import normalize

from PIL import Image
from pypdfium2.raw import FPDFText_GetUnicode


def _chars(text):
    return Counter(c for c in normalize("NFKC", text) if not c.isspace())


def _glyphs(page, size):
    w, h = page.get_size()
    sx, sy = size[0] / w, size[1] / h
    with closing(page.get_textpage()) as text:
        for i in range(text.count_chars()):
            c = chr(FPDFText_GetUnicode(text, i))
            if not c or c.isspace() or c == "\0":
                continue
            left, bottom, right, top = text.get_charbox(i)
            yield c, left * sx, (h - top) * sy, right * sx, (h - bottom) * sy


def _text_stats(glyphs, obj, value, slot, used):
    x, y, width, height = obj["position_pt"]
    chars = []
    centers = []
    overlap = False
    for index, (c, left, top, right, bottom) in enumerate(glyphs):
        if x - 2 <= (left + right) / 2 <= x + width + 2 and y - 2 <= (top + bottom) / 2 <= y + height + 2:
            overlap |= index in used
            used.add(index)
            chars.append(c)
            centers.append((top + bottom) / 2)
    expected = "".join(cell for row in value for cell in row) if slot.type == "table" else value
    missing = _chars(expected) - _chars("".join(chars))
    result = dict(expected_chars=_chars(expected).total(), missing_chars=missing.total())
    if slot.type == "text":
        lines = []
        for cy in sorted(centers):
            if not lines or cy - lines[-1][0] > slot.font_size * 0.65:
                lines.append([cy, 1])
            else:
                lines[-1][1] += 1
        result.update(lines=len(lines), max_lines=slot.max_lines, last_line_chars=lines[-1][1] if lines else 0)
    return result, overlap


def inspect_page(page, preview, slide, size, sample, case, native):
    """在原始槽位内核对 PDF 字符和估计行数，和原生回读证据一起交给人工确认。"""
    by_name = {s.object_name: k for k, s in sample.slots.items()}
    objects = {o["name"]: o for o in slide["elements"]}
    issues = [i | {"slot": by_name.get(i.get("object_name"))} for i in native]
    stats = {}

    def flag(code, problem, key=None, status="review"):
        issues.append(dict(status=status, code=code, slot=key, problem=problem,
                           object_name=sample.slots[key].object_name if key else None))

    if slide["hidden"]:
        flag("hidden_slide", "原页为隐藏页，请确认是否应保留")
    if not case["lesson_id"]:
        flag("synthetic", "未匹配到真实教学页，仅验证结构与容量")
    with Image.open(preview) as image:
        if all(lo == hi for lo, hi in image.convert("RGB").getextrema()):
            flag("blank_page", "渲染结果为纯色，核查页面内容和渲染服务", status="blocked")
    glyphs = list(_glyphs(page, size))
    outside = sum(left < -2 or top < -2 or right > size[0] + 2 or bottom > size[1] + 2
                  for _, left, top, right, bottom in glyphs)
    if outside:
        flag("page_bounds", f"{outside} 个字符超出页面边界，请核对预览与原页")
    used = set()
    for key, slot in sample.slots.items():
        if slot.type == "image":
            asset = case["images"][key]
            ratio = asset["width"] / asset["height"] / slot.aspect_ratio
            fraction = min(ratio, 1 / ratio)
            cover = asset["fit"] == "cover"
            loss = round(1 - fraction, 5)
            unknown = any(i["code"] in ("package", "objects") or
                          (i["object_name"] == slot.object_name and i["code"] in ("binding", "type")) for i in native)
            wrong = any(i["code"] == "image" and i["object_name"] == slot.object_name for i in native)
            stats[key] = dict(asset_id=case["assets"][key], focus=case["focus"].get(key, ""),
                              image_bytes_match=None if unknown else not wrong,
                              fit=asset["fit"], crop_fraction=loss if cover else 0,
                              slot_usage=1 if cover else round(fraction, 5), priority=loss > 0.25)
            if cover and loss > 0.001:
                flag("image_crop", f"铺满裁去 {loss:.1%}，对照原图确认教学焦点是否可见", key)
            continue
        evidence, overlap = _text_stats(glyphs, objects[slot.object_name], case["bindings"][key], slot, used)
        stats[key] = evidence
        if overlap:
            flag("ambiguous_text", "同一字符落入多个槽位，需对照预览核实归属与遮挡", key)
        if case["kind"] == "limit" and key in case["untested"]:
            ratio = case["measures"][key]["fill_ratio"]
            flag("low_coverage", f"临界内容只填到估算容量的 {ratio:.1%}，建议补充更长的案例", key)
        if evidence["missing_chars"]:
            flag("box_text", f"框内未定位到 {evidence['missing_chars']} 个预期字符，检查溢出、字体或遮挡", key)
        if slot.type == "text" and evidence["lines"] > slot.max_lines:
            flag("line_count", f"估算显示 {evidence['lines']} 行，超过清单 {slot.max_lines} 行，建议缩短内容复测", key)
        elif slot.type == "text" and evidence["lines"] > 1 and evidence["last_line_chars"] == 1:
            flag("short_line", "末行仅一个字符，检查标点或换行", key)
    return dict(case_id=case["case_id"], kind=case["kind"], preview="previews/" + preview.name,
                issues=issues, slots=stats)
