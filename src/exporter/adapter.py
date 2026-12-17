import json
from pathlib import Path

from src.agents.pipeline import fingerprint
from src.schemas import Lesson, Manifest, Page, Production, Sample
from src.tools.templates import validate_inputs


def _page_request(page: Production, source: Page, sample: Sample, lesson: Lesson, lesson_dir: Path):
    slots = sample.slots
    image_keys = [k for k, slot in slots.items() if slot.type == "image"]
    missing = page.bindings.keys() ^ (slots.keys() - set(image_keys))
    if missing:
        raise ValueError(f"{page.page_id} 槽位不匹配 {sorted(missing)}")
    if len(image_keys) != len(source.asset_ids) or page.assets != dict(zip(image_keys, source.asset_ids)):
        raise ValueError(f"{page.page_id} 图片槽位与课程素材不匹配")
    if len({s.object_name for s in slots.values()}) != len(slots):
        raise ValueError(f"{page.page_id} 样板对象名重复")

    texts, tables, images, bold = {}, {}, {}, {}
    for key, slot in slots.items():
        name = slot.object_name
        if slot.type == "image":
            asset = lesson.assets[page.assets[key]]
            images[name] = {"path": str(lesson_dir / asset.path), "description": asset.description,
                            "width": asset.width, "height": asset.height, "fit": asset.fit_mode}
        elif slot.type == "table":
            rows = page.bindings[key]
            if (not isinstance(rows, list) or not rows or len(rows) > slot.rows
                    or any(len(row) != slot.columns for row in rows)):
                raise ValueError(f"{page.page_id}.{key} 表格行列与样板不符")
            tables[name] = rows
        else:
            if not isinstance(page.bindings[key], str):
                raise ValueError(f"{page.page_id}.{key} 槽位需要文字")
            texts[name] = page.bindings[key]
    for key, phrase in page.overrides.items():
        if key not in slots or phrase not in texts.get(slots[key].object_name, ""):
            raise ValueError(f"{page.page_id}.{key} 强调内容不在文字中")
        bold[slots[key].object_name] = phrase
    return {"page_id": page.page_id, "source_slide": sample.source_slide, "texts": texts,
            "images": images, "tables": tables, "bold": bold, "speaker_notes": page.speaker_notes}


def build_request(folder: Path) -> dict:
    """核对运行快照与本地素材版本，再将制作稿的槽位名映射到模板原生对象。"""
    meta = json.loads((folder / "model.json").read_bytes())
    draft = json.loads((folder / "production.json").read_bytes())
    lesson = Lesson.model_validate_json((folder / "content.json").read_bytes())
    theme = Manifest.model_validate_json((folder / "manifest.json").read_bytes())
    if meta["run_id"] != folder.name:
        raise ValueError("运行编号与目录不符")
    for data in (meta, draft):
        if (data["lesson_id"], data["lesson_version"]) != (lesson.lesson_id, lesson.version):
            raise ValueError("课程编号或版本与内容稿不符")
    if (meta["theme_id"], meta["theme_version"]) != (theme.theme_id, theme.version):
        raise ValueError("主题编号或版本与样板清单不符")

    root = Path("benchmarks").resolve()
    lesson_dir = root / "lessons" / lesson.lesson_id
    theme_dir = root / "themes" / theme.theme_id
    files = {".json", ".jpg", ".png", ".pptx"}
    for kind, path, snapshot, label in [
        ("lesson", lesson_dir / "content.json", lesson, "课程"),
        ("theme", theme_dir / "manifest.json", theme, "主题"),
    ]:
        if type(snapshot).model_validate_json(path.read_bytes()) != snapshot:
            raise ValueError(f"{label}快照与本地 {path.name} 不符")
        if fingerprint(path.parent, files) != meta[f"{kind}_sha256"]:
            raise ValueError(f"{label}文件指纹不符，请恢复生成制作稿时的版本")
    validate_inputs(lesson, theme, lesson_dir, theme_dir)

    pages = [Production.model_validate(row) for row in draft["pages"]]
    if [p.page_id for p in pages] != [p.page_id for p in lesson.pages]:
        raise ValueError("制作稿页序或页数与内容稿不符")
    samples = {s.sample_id: s for s in theme.samples}
    requests = []
    for page, source in zip(pages, lesson.pages):
        if page.based_on_content_revision != source.revision:
            raise ValueError(f"{page.page_id} 引用的内容稿版本不符")
        if (page.theme_id, page.theme_version) != (theme.theme_id, theme.version):
            raise ValueError(f"{page.page_id} 主题编号或版本不符")
        if page.sample_id not in samples:
            raise ValueError(f"{page.page_id} 样板不存在 {page.sample_id}")
        requests.append(_page_request(page, source, samples[page.sample_id], lesson, lesson_dir))
    return {"template": str(theme_dir / theme.template_file), "title": lesson.title, "pages": requests}
