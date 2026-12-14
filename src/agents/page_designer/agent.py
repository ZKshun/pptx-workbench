from pathlib import Path

from src.schemas import Lesson, Manifest, Plan
from src.tools.templates import candidates


def design(lesson: Lesson, manifest: Manifest, theme_dir: Path, complete) -> Plan:
    """整课一次选型，同一样板的预览仅发送一次。"""
    pages, catalog, previews = [], {}, {}
    for page in lesson.pages:
        choices = candidates(page, manifest)
        pages.append({**page.model_dump(exclude_defaults=True),
                      "candidates": [s.sample_id for s in choices]})
        for sample in choices:
            catalog[sample.sample_id] = sample.model_dump(
                exclude={"preview", "source_slide"}, exclude_none=True)
            previews[sample.sample_id] = theme_dir / sample.preview
    data = {"lesson": lesson.title, "audience": lesson.audience, "pages": pages,
            "assets": {k: a.description for k, a in lesson.assets.items()}, "samples": catalog}
    plan = Plan.model_validate(complete(Path(__file__).with_name("prompt.md"), data, previews))
    if [d.page_id for d in plan.pages] != [p.page_id for p in lesson.pages]:
        raise ValueError("设计稿缺页、重复或页序错误")
    for choice, page in zip(plan.pages, pages):
        if choice.sample_id not in page["candidates"]:
            raise ValueError(f"{choice.page_id} 选择了候选之外的样板 {choice.sample_id}")
    return plan
