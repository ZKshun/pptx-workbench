from pathlib import Path

from src.schemas import Lesson, Manifest, Plan
from src.tools.templates import candidates, image_fit


def design(lesson: Lesson, manifest: Manifest, theme_dir: Path, lesson_dir: Path, complete) -> Plan:
    """整课一次选型，分别标记并去重候选预览和本课使用的素材。"""
    pages, catalog, previews, assets = [], {}, {}, {}
    for page in lesson.pages:
        choices = candidates(page, manifest, lesson.assets)
        item = page.model_dump(exclude_defaults=True)
        item["candidates"] = [s.sample_id for s in choices]
        if page.asset_ids:
            item["image_fit"] = {s.sample_id: image_fit(page, s, lesson.assets) for s in choices}
        pages.append(item)
        for key in page.asset_ids:
            asset = lesson.assets[key]
            assets[key] = {**asset.model_dump(exclude={"path"}), "aspect_ratio": round(asset.width / asset.height, 4)}
            previews[f"asset:{key}"] = lesson_dir / asset.path
        for sample in choices:
            catalog[sample.sample_id] = sample.model_dump(
                exclude={"preview", "source_slide"}, exclude_none=True)
            previews[f"sample:{sample.sample_id}"] = theme_dir / sample.preview
    data = {"lesson": lesson.title, "audience": lesson.audience, "pages": pages,
            "assets": assets, "samples": catalog}
    plan = Plan.model_validate(complete(Path(__file__).with_name("prompt.md"), data, previews))
    if [d.page_id for d in plan.pages] != [p.page_id for p in lesson.pages]:
        raise ValueError("设计稿缺页、重复或页序错误")
    for choice, page in zip(plan.pages, pages):
        if choice.sample_id not in page["candidates"]:
            raise ValueError(f"{choice.page_id} 选择了候选之外的样板 {choice.sample_id}")
    return plan
