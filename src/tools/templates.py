from math import ceil
from unicodedata import east_asian_width

from src.schemas import Lesson, Manifest, Page, Sample, Slot


def fits(text: str, slot: Slot) -> bool:
    def lines(line):
        width = sum(2 if east_asian_width(c) in "WFA" else 1 for c in line)
        return max(1, ceil(width / (slot.line_chars * 2)))

    return sum(lines(line) for line in text.split("\n")) <= slot.max_lines


def validate_inputs(lesson: Lesson, manifest: Manifest, lesson_dir, theme_dir):
    """在调用模型前核对内容引用、文件及样板结构。"""
    if len({p.page_id for p in lesson.pages}) != len(lesson.pages):
        raise ValueError("教学内容稿页码重复")
    for page in lesson.pages:
        if any(r.source_id not in lesson.sources for r in page.source_refs):
            raise ValueError(f"{page.page_id} 来源不存在")
        for key in page.asset_ids:
            if key not in lesson.assets or not (lesson_dir / lesson.assets[key].path).is_file():
                raise ValueError(f"{page.page_id} 素材不存在 {key}")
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
            if slot.type == "text" and not (slot.max_lines and slot.line_chars):
                raise ValueError(f"{sample.sample_id}.{key} 缺少文字容量")
            if slot.type == "table" and not (slot.rows and slot.columns):
                raise ValueError(f"{sample.sample_id}.{key} 缺少表格容量")


def candidates(page: Page, manifest: Manifest) -> list[Sample]:
    """先匹配用途和结构，再按正文可容纳程度与用途优先级排序。"""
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
        ranked.append((compression, sample.suitable_for.index(page.intent), sample))
    if not ranked:
        raise ValueError(f"{page.page_id} 没有匹配的样板")
    return [entry[2] for entry in sorted(ranked, key=lambda item: item[:2])[:3]]
