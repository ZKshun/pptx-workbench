from difflib import SequenceMatcher
from pathlib import Path

from src.schemas import Design, Draft, Lesson, Manifest, Page, Production, Sample
from src.tools.templates import fits


def merge_notes(original: str, supplement: str) -> str:
    extra = supplement.strip().removeprefix(original).strip()
    if extra in original or SequenceMatcher(None, original, extra).ratio() >= 0.8:
        return original
    return original + "\n" + extra


def produce(lesson: Lesson, page: Page, choice: Design, manifest: Manifest,
            sample: Sample, theme_dir: Path, complete) -> Production:
    """单页制作，锁定样板、标题、表题、数据表与原始讲者备注。"""
    text = {k: s.model_dump(exclude={"object_name", "type"}, exclude_none=True)
            for k, s in sample.slots.items() if s.type == "text" and k != "title"}
    images = [k for k, s in sample.slots.items() if s.type == "image"]
    data = {"lesson": lesson.title, "audience": lesson.audience, "page": page.model_dump(),
            "design": choice.model_dump(), "text_slots": text, "image_slots": images,
            "assets": {k: lesson.assets[k].description for k in page.asset_ids}}
    preview = {f"sample:{sample.sample_id}": theme_dir / sample.preview}
    draft = Draft.model_validate(complete(Path(__file__).with_name("prompt.md"), data, preview))
    if draft.bindings.keys() != text.keys():
        raise ValueError(f"文字槽位不符 {draft.bindings.keys() ^ text.keys()}")
    if draft.assets != dict(zip(images, page.asset_ids, strict=True)):
        raise ValueError("素材与图槽顺序不符")
    if page.table:
        draft.bindings["label"] = page.sections[0].title
    for key, value in draft.bindings.items():
        if not fits(value, sample.slots[key]):
            raise ValueError(f"{key} 超出文字容量")
    for term in page.required_terms:
        if not any(term in value for value in draft.bindings.values()):
            raise ValueError(f"正文缺少必需内容 {term}")
    overrides = {}
    for key, phrase in draft.overrides.items():
        if phrase not in draft.bindings.get(key, ""):
            raise ValueError(f"{key} 强调内容不在正文中")
        if (sample.slots[key].visual_role == "supporting" and phrase != draft.bindings[key]
                and not any(c in phrase for c in "\r\n，。！？；")):
            overrides[key] = phrase
    bindings = {"title": page.title, **draft.bindings}
    if page.table:
        bindings["table"] = page.table
    notes = merge_notes(page.speaker_notes, draft.speaker_notes)
    return Production(**choice.model_dump(), revision=1, based_on_content_revision=page.revision,
                      theme_id=manifest.theme_id, theme_version=manifest.version, bindings=bindings,
                      speaker_notes=notes, assets=draft.assets, overrides=overrides)
