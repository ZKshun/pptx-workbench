from pathlib import Path

from src.schemas import Lesson, Manifest
from src.tools.templates import candidates, validate_inputs
from template_build.storage import digest


def initial_decision(number, record):
    info = record["analysis"]
    if record["sample"]:
        return dict(slide_number=number, decision="candidate", reason=info["content_structure"])
    reasons = [o["reason"] for o in info["review"]]
    reasons.extend(i["problem"] for i in info["issues"] if i["blocks_trial"])
    exclude = info["exclude_reason"]
    return dict(slide_number=number, decision="exclude" if exclude else "review",
                reason=exclude or "，".join(reasons), issues=info["issues"])


def _coverage(samples, folder, manifest):
    coverage = {}
    if samples:
        draft = manifest(samples)
        for path in sorted(Path("benchmarks/lessons").glob("*/content.json")):
            lesson = Lesson.model_validate_json(path.read_bytes())
            validate_inputs(lesson, draft, path.parent, folder)
            for page in lesson.pages:
                try:
                    choices = candidates(page, draft, lesson.assets)
                except ValueError as exc:
                    if "没有匹配的样板" not in str(exc):
                        raise
                    choices = []
                coverage[f"{lesson.lesson_id}/{page.page_id}"] = [s.source_slide for s in choices]
    return coverage


def assemble(folder, run, records, decisions, source_sha):
    """仅对已知基准原稿复跑四套课程，去重造成新增缺口时恢复对应变体。"""
    def manifest(samples):
        return Manifest(theme_id=f"draft-{folder.name}", version=run.name, name="教学样板候选",
                        template_file="source.pptx", samples=samples)

    def retained():
        return [records[n]["sample"] for n, d in decisions.items() if d["decision"] == "candidate"]

    before = [r["sample"] for r in records.values() if r["sample"]]
    plan = {"analysis_complete": True, "ready_for_trial": bool(before), "pages": []}
    if before and any(digest(f) == source_sha for f in Path("benchmarks/themes").glob("*/template.pptx")):
        original = _coverage(before, folder, manifest)
        result = _coverage(retained(), folder, manifest)
        lost = [k for k in original if original[k] and not result[k]]
        for key in lost:
            n = original[key][0]
            decisions[n] = dict(slide_number=n, decision="candidate", reason=f"保留基准课 {key} 的可选样板")
        if lost:
            result = _coverage(retained(), folder, manifest)
        plan["benchmark"] = {"before": original, "after": result, "restored_for": lost}
    styles = {}
    for n, item in decisions.items():
        analysis = records[n]["analysis"]
        plan["pages"].append(item | {k: analysis[k] for k in
                                     ("name", "page_category", "layout_type", "suitable_for", "limitations")})
        styles.setdefault(analysis["style"], []).append(n)
    plan["styles"] = styles
    kept = retained()
    for s in kept:
        if not (folder / s["preview"]).is_file():
            raise ValueError(f"预览不存在 {s['preview']}")
    plan["capabilities"] = [{k: s[k] for k in ("source_slide", "section_count", "required_image_count",
                                                 "supported_elements", "content_structure", "suitable_for")}
                            for s in kept]
    coverage = {}
    for sample in kept:
        table = sample["slots"].get("table", {})
        for intent in sample["suitable_for"]:
            key = (intent, sample["section_count"], sample["required_image_count"],
                   table.get("rows"), table.get("columns"))
            coverage.setdefault(key, []).append(sample["source_slide"])
    plan["intent_coverage"] = [
        dict(intent=intent, section_count=sections, required_image_count=images,
             rows=rows, columns=cols, pages=pages)
        for (intent, sections, images, rows, cols), pages in coverage.items()
    ]
    draft = manifest(kept).model_dump(mode="json", exclude_none=True) if kept else None
    return plan, draft
