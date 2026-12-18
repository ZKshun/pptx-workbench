from collections import defaultdict
from hashlib import file_digest
from math import ceil
from pathlib import Path
from zipfile import ZipFile

from PIL import Image, ImageDraw


def _ref(index):
    result = ""
    while index:
        index, digit = divmod(index - 1, 26)
        result = chr(97 + digit) + result
    return result


def _overview(slides, folder, path):
    columns = min(4, len(slides))
    sheet = Image.new("RGB", (columns * 260, ceil(len(slides) / columns) * 170), "#f0f0f0")
    draw = ImageDraw.Draw(sheet)
    for i, slide in enumerate(slides):
        x, y = i % columns * 260, i // columns * 170
        draw.text((x + 3, y + 1), str(slide["slide_number"]), fill="black", font_size=16)
        with Image.open(folder / slide["preview"]) as image:
            image.thumbnail((256, 144))
            sheet.paste(image, (x + (260 - image.width) // 2, y + 22))
    sheet.save(path)


def _object(obj):
    # 只提供判断内容和版式所需的字段，组合、表格、填充中也不传原名或资源路径。
    fields = ("type", "position_pt", "group_position_pt", "z_order", "text", "font_size",
              "has_first_run", "geometry", "aspect_ratio", "crop", "rows", "columns")
    item = {k: obj[k] for k in fields if k in obj}
    if obj.get("rotation"):
        item["rotation"] = obj["rotation"]
    if "placeholder" in obj:
        item["placeholder"] = obj["placeholder"].get("type", "obj")
    if obj.get("fill"):
        item["fill"] = {k: v for k, v in obj["fill"].items() if k in ("type", "color")}
    runs = [r for p in obj.get("paragraphs", []) for r in p["runs"]]
    if runs:
        item.update({k: v for k, v in runs[0].items() if k in ("bold", "color") and v is not None})
    if obj.get("type") == "formula":
        item["math_tokens"] = [r["math_tokens"] for r in runs if "math_tokens" in r]
    if "children" in obj:
        item["children"] = [_object(child) for child in obj["children"]]
    if "cells" in obj:
        item["cells"] = [[cell["text"] for cell in row] for row in obj["cells"]]
    return item


def _box(obj, size):
    return tuple(v / dim for v, dim in zip(obj["position_pt"], size * 2))


def _image_digests(slides, path):
    media = {o["media"] for slide in slides for o in slide["elements"]
             if o["type"] == "image" and o.get("media")}
    digests = {}
    if media:
        with ZipFile(path) as deck:
            for name in media:
                with deck.open(name) as stream:
                    digests[name] = file_digest(stream, "sha256").digest()
    return digests


def _image_area(box, size, texts):
    if not box or not box[2] or not box[3]:
        return {"area_ratio": None, "text_overlap_ratio": None}
    x, y, w, h = box
    overlap = max((max(0, min(x + w, a + c) - max(x, a)) * max(0, min(y + h, b + d) - max(y, b))
                   for a, b, c, d in texts), default=0)
    return {"area_ratio": round(w * h / (size[0] * size[1]), 4),
            "text_overlap_ratio": round(overlap / (w * h), 4)}


def prepare(data: dict, folder: Path, run: Path) -> dict[int, tuple[dict, dict[str, Path], dict[str, dict]]]:
    """生成有相邻页的分段总览，向模型提供匿名对象，原生映射仅在本地使用。"""
    slides, size = data["slides"], data["size_pt"]
    regions = defaultdict(dict)
    digests = _image_digests(slides, folder / "source.pptx")
    occurrences = defaultdict(list)

    def region(obj):
        return obj["type"], tuple(round(v, 2) for v in _box(obj, size))

    for slide in slides:
        for j, obj in enumerate(slide["elements"], 1):
            digest = digests.get(obj.get("media"))
            if digest:
                occurrences[digest].append({"slide_number": slide["slide_number"], "ref": _ref(j)})
            if obj["position_pt"]:
                regions[region(obj)][slide["slide_number"]] = (
                    obj.get("text"), digest, obj.get("cells"), obj.get("fill"))

    result = {}
    for i, slide in enumerate(slides):
        if i % 24 == 0:
            chunk = slides[max(0, i - 1):i + 25]
            overview = run / f"overview-{i // 24 + 1:02d}.png"
            _overview(chunk, folder, overview)
            pages = [s["slide_number"] for s in chunk]
        number = slide["slide_number"]
        refs = {_ref(j): obj for j, obj in enumerate(slide["elements"], 1)}
        objects = []
        texts = [o["position_pt"] for o in refs.values() if o.get("text") and o["position_pt"]]
        for ref, obj in refs.items():
            item = dict(ref=ref, **_object(obj))
            repeated = regions[region(obj)] if obj["position_pt"] else {}
            if len(repeated) > 1:
                item["repeat"] = {"pages": len(repeated),
                                  "changed": any(v != repeated[number] for v in repeated.values())}
            if obj["type"] == "image":
                other = occurrences[digests.get(obj.get("media"))]
                item.update(source="slide", same_image_on=[p for p in other if p["slide_number"] != number],
                            **_image_area(obj["position_pt"], size, texts))
            objects.append(item)
        layers = {k: [_object(o) for o in data["layers"][slide[k]]["elements"]]
                  for k in ("layout", "master")}
        for layer, elements in layers.items():
            for item in elements:
                if item["type"] == "image":
                    item["source"] = layer
        bg = slide["background"]
        warnings = ["对象名称缺失或重复" if w.startswith("对象名称缺失或重复") else w.rsplit(") ", 1)[-1]
                    for w in slide["warnings"]]
        context = {"slide_number": number, "page_count": len(slides), "overview_pages": pages,
                   "size_pt": size, "objects": objects, "layers": layers,
                   "background": {"source": bg.get("source"), **_object(bg)},
                   "hidden": slide["hidden"], "has_notes_body": slide["has_notes_body"],
                   "has_animation": slide["has_animation"], "warnings": warnings}
        result[number] = context, {"overview": overview, "page": folder / slide["preview"]}, refs
    return result


def review_image_conflicts(inputs, records) -> set[int]:
    """同图跨页角色冲突时复核固定页，人工确认后保留非阻断记录。"""
    slots = {(n, s["ref"]) for n, record in records.items() if record["sample"]
             for s in record["analysis"]["slots"]}
    changed = set()
    for n, record in records.items():
        if not record["sample"]:
            continue
        analysis = record["analysis"]
        fixed = {o["ref"] for o in analysis["fixed"]}
        for obj in inputs[n][0]["objects"]:
            if obj["type"] != "image" or obj["ref"] not in fixed:
                continue
            peers = sorted({p["slide_number"] for p in obj["same_image_on"]
                            if (p["slide_number"], p["ref"]) in slots})
            if not peers:
                continue
            confirmed = bool(record.get("correction"))
            issue = dict(ref=obj["ref"], source="native", blocks_trial=not confirmed,
                         problem=f"本页固定图片在第 {'、'.join(map(str, peers))} 页作为替换槽位",
                         action="已人工确认保留原图" if confirmed else "核对换课后能否保留原图并确认图片去向")
            if issue not in analysis["issues"]:
                analysis["issues"].append(issue)
                changed.add(n)
            if not confirmed:
                record["sample"] = None
    return changed


def comparison_groups(data: dict, samples: list[dict]) -> list[list[int]]:
    """按槽位结构筛选，几何近似、教学用途相近或模型提议的页对交给第二轮比较。"""
    features = {}
    for sample in samples:
        n = sample["source_slide"]
        native = {obj["name"]: obj for obj in data["slides"][n - 1]["elements"]}
        slots = [sample["slots"][key] for key in sorted(sample["slots"])]
        types = sorted((s["type"], s.get("columns")) for s in slots)
        boxes = [_box(native[s["object_name"]], data["size_pt"]) for s in slots]
        roles = sorted(s["visual_role"] for s in slots)
        features[n] = (sample["section_count"], types), boxes, (sample["suitable_for"][0], roles)

    hints = {(s["source_slide"], n) for s in samples for n in s.get("similar_slides", [])}

    def related(a, b):
        shape, boxes, use = features[a]
        other, targets, purpose = features[b]
        if shape != other:
            return False
        if use == purpose or (a, b) in hints or (b, a) in hints:
            return True
        return all(abs(x - y) <= 0.04 for box, target in zip(boxes, targets)
                   for x, y in zip(box, target))

    remaining = set(features)
    groups = []
    while remaining:
        group = [remaining.pop()]
        for n in group:
            matches = {m for m in remaining if related(n, m)}
            remaining -= matches
            group.extend(matches)
        if len(group) > 1:
            groups.append(sorted(group))
    return sorted(groups)
