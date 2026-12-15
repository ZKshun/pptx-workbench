from math import ceil
from unicodedata import east_asian_width

from PIL import Image

from src.schemas import Asset, Lesson, Manifest, Page, Sample, Slot


def fits(text: str, slot: Slot) -> bool:
    def lines(line):
        width = sum(2 if east_asian_width(c) in "WFA" else 1 for c in line)
        return max(1, ceil(width / (slot.line_chars * 2)))

    return sum(lines(line) for line in text.split("\n")) <= slot.max_lines


def validate_inputs(lesson: Lesson, manifest: Manifest, lesson_dir, theme_dir):
    """在调用模型前核对内容引用、文件及样板结构。"""
    if len({p.page_id for p in lesson.pages}) != len(lesson.pages):
        raise ValueError("教学内容稿页码重复")
    checked = set()
    for page in lesson.pages:
        if any(r.source_id not in lesson.sources for r in page.source_refs):
            raise ValueError(f"{page.page_id} 来源不存在")
        for key in page.asset_ids:
            if key in checked:
                continue
            if key not in lesson.assets or not (lesson_dir / lesson.assets[key].path).is_file():
                raise ValueError(f"{page.page_id} 素材不存在 {key}")
            asset = lesson.assets[key]
            with Image.open(lesson_dir / asset.path) as image:
                if image.size != (asset.width, asset.height):
                    raise ValueError(f"{page.page_id} 素材尺寸与原图不符 {key}")
            checked.add(key)
    if not (theme_dir / manifest.template_file).is_file():
        raise ValueError("缺少原生模板")
    if len({s.sample_id for s in manifest.samples}) != len(manifest.samples):
        raise ValueError("样板编号重复")
    for sample in manifest.samples:
        kinds = [s.type for s in sample.slots.values()]
        if (set(kinds) != set(sample.supported_elements)
                or kinds.count("image") != sample.required_image_count
                or "title" not in sample.slots
                or not (theme_dir / sample.preview).is_file()):
            raise ValueError(f"{sample.sample_id} 样板描述或预览不完整")
        for key, slot in sample.slots.items():
            if slot.type == "text" and not (slot.max_lines and slot.line_chars and slot.font_size):
                raise ValueError(f"{sample.sample_id}.{key} 缺少文字容量或字号")
            if slot.type == "image" and not (slot.width_pt and slot.height_pt and slot.aspect_ratio):
                raise ValueError(f"{sample.sample_id}.{key} 缺少图片槽尺寸或比例")
            if slot.type == "table" and not (slot.rows and slot.columns):
                raise ValueError(f"{sample.sample_id}.{key} 缺少表格容量")


def image_fit(page: Page, sample: Sample, assets: dict[str, Asset]) -> dict:
    """按绑定顺序估算完整显示时的占用面积或铺满时损失的原图面积。"""
    slots = [(k, s) for k, s in sample.slots.items() if s.type == "image"]
    result = {}
    for (key, slot), asset_id in zip(slots, page.asset_ids, strict=True):
        asset = assets[asset_id]
        ratio = (asset.width / asset.height) / slot.aspect_ratio
        fit = min(ratio, 1 / ratio)
        if asset.fit_mode == "contain":
            scale = min(slot.width_pt / asset.width, slot.height_pt / asset.height)
            result[key] = {"asset_id": asset_id, "slot_usage": round(fit, 4),
                           "display_width_pt": round(asset.width * scale, 1),
                           "display_height_pt": round(asset.height * scale, 1)}
        else:
            result[key] = {"asset_id": asset_id, "crop_fraction": round(1 - fit, 4)}
    return result


def candidates(page: Page, manifest: Manifest, assets: dict[str, Asset]) -> list[Sample]:
    """先匹配用途和结构，再依次比较正文压缩量、最不匹配的图槽和用途顺序。"""
    ranked = []
    for sample in manifest.samples:
        if (page.intent not in sample.suitable_for
                or len(page.sections) != sample.section_count
                or len(page.asset_ids) != sample.required_image_count
                or bool(page.table) != ("table" in sample.supported_elements)
                or not fits(page.title, sample.slots["title"])):
            continue
        if page.table:
            table = sample.slots["table"]
            if len(page.table) > table.rows or any(len(r) != table.columns for r in page.table):
                continue
        bodies = [slot for key, slot in sample.slots.items() if key.endswith("body")]
        compression = sum(not fits("\n".join(s.points), slot)
                          for s, slot in zip(page.sections, bodies, strict=True))
        fit = image_fit(page, sample, assets)
        loss = max((v["crop_fraction"] if "crop_fraction" in v else 1 - v["slot_usage"]
                    for v in fit.values()), default=0)
        ranked.append((compression, loss, sample.suitable_for.index(page.intent), sample))
    if not ranked:
        raise ValueError(f"{page.page_id} 没有匹配的样板")
    return [entry[-1] for entry in sorted(ranked, key=lambda item: item[:-1])[:3]]
