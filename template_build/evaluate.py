import argparse
import json
from pathlib import Path

from src.schemas import Lesson, Manifest
from src.tools.templates import candidates, fits, validate_inputs
from template_build.analyzer.runtime import read_snapshot
from template_build.storage import digest


def _choices(lesson, page, manifest):
    if manifest is None:
        return []
    try:
        return [s.source_slide for s in candidates(page, manifest, lesson.assets)]
    except ValueError as exc:
        if str(exc) != f"{page.page_id} 没有匹配的样板":
            raise
        return []


def evaluate(run: Path, theme_dir: Path) -> dict:
    """分析完成后才读取人工清单。逐页按原生对象评估槽位，按源页码对照课程候选。"""
    folder = run.parent.parent
    plan = json.loads((run / "plan.json").read_bytes())
    if not plan["analysis_complete"]:
        raise ValueError("分析未完成，不能评分")
    meta = json.loads((run / "run.json").read_bytes())
    if meta["status"] != "completed" or (meta["analysis_id"], meta["task_id"]) != (run.name, folder.name):
        raise ValueError("分析批次未完成或与任务不匹配")
    slides = read_snapshot(folder, meta["config"]["inputs"])["slides"]
    reference = Manifest.model_validate_json((theme_dir / "manifest.json").read_bytes())
    source = folder / "source.pptx"
    if digest(source) != digest(theme_dir / reference.template_file):
        raise ValueError("原稿与基准主题不匹配")
    draft = None
    if plan["ready_for_trial"]:
        draft = Manifest.model_validate_json((run / "manifest.draft.json").read_bytes())

    expected = found = hits = fixed_text = 0
    image_expected = image_predicted = image_hits = 0
    image_false_positives, image_misses, image_reviews = [], [], []
    mistaken, role_errors, order_errors = [], [], []
    key_errors, intent_changes = [], []
    for sample in reference.samples:
        number = sample.source_slide
        page = json.loads((run / "pages" / f"{number:02d}.json").read_bytes())
        if page["analysis"]["slide_number"] != number:
            raise ValueError(f"第 {number} 页分析结果错位")
        objects = {o["id"]: o for o in slides[number - 1]["elements"]}
        truth = {s.object_name: s for s in sample.slots.values()}
        keys = {s.object_name: k for k, s in sample.slots.items()}
        analysis = page["analysis"]
        predicted = analysis["suitable_for"]
        if predicted != sample.suitable_for:
            intent_changes.append({"page": number, "before": sample.suitable_for, "after": predicted})
        fixed = {o["name"] for o in objects.values() if o["type"] == "text"} - truth.keys()
        expected += len(truth)
        fixed_text += len(fixed)
        wanted = {name for name, slot in truth.items() if slot.type == "image"}
        review = {s["ref"] for s in analysis["review"]}
        review.update(i["ref"] for i in analysis["issues"] if i["blocks_trial"] and i["ref"])
        for ref in sorted(review):
            obj = objects[page["refs"][ref]["id"]]
            if obj["type"] == "image":
                image_reviews.append([number, obj["name"]])
        selected = set()
        bodies = []
        for slot in analysis["slots"]:
            ref = page["refs"][slot["ref"]]
            native = objects[ref["id"]]
            name = native["name"]
            if name != ref["name"] or ref["group_path"] != native["group_path"]:
                raise ValueError(f"第 {number} 页对象映射与原稿不匹配")
            if native["type"] == "image" and slot["ref"] not in review:
                selected.add(name)
            found += 1
            if name in fixed:
                mistaken.append([number, name])
            if name in truth:
                hits += 1
                if keys[name] != slot["key"]:
                    key_errors.append([number, name, keys[name], slot["key"]])
                if slot["visual_role"] != truth[name].visual_role:
                    role_errors.append([number, name])
            if slot["key"].endswith("body"):
                bodies.append(name)
        image_expected += len(wanted)
        image_predicted += len(selected)
        image_hits += len(wanted & selected)
        image_false_positives.extend([number, name] for name in sorted(selected - wanted))
        image_misses.extend([number, name] for name in sorted(wanted - selected))
        if bodies != [s.object_name for k, s in sample.slots.items() if k.endswith("body")]:
            order_errors.append(number)

    by_slide = {s.source_slide: s for s in draft.samples} if draft else {}
    courses = {}
    changed, lost, no_overlap, compression_risk = [], [], [], []
    for path in sorted(Path("benchmarks/lessons").glob("*/content.json")):
        lesson = Lesson.model_validate_json(path.read_bytes())
        if draft:
            validate_inputs(lesson, draft, path.parent, folder)
        stats = dict(pages=len(lesson.pages), coverage_before=0, coverage_after=0,
                     top3_overlap=0, first_same=0, compression_risk=0)
        courses[lesson.lesson_id] = stats
        for page in lesson.pages:
            old, new = (_choices(lesson, page, m) for m in (reference, draft))
            stats["coverage_before"] += bool(old)
            stats["coverage_after"] += bool(new)
            key = f"{lesson.lesson_id}/{page.page_id}"
            if old and not new:
                lost.append(key)
            if old != new:
                changed.append({"page": key, "before": old, "after": new})
            if old and new:
                if set(old) & set(new):
                    stats["top3_overlap"] += 1
                else:
                    no_overlap.append(key)
                stats["first_same"] += old[0] == new[0]
            if new:
                slots = by_slide[new[0]].slots
                bodies = [k for k in slots if k.endswith("body")]
                overflow = [k for k, section in zip(bodies, page.sections, strict=True)
                            if not fits("\n".join(section.points), slots[k])]
                if overflow:
                    stats["compression_risk"] += 1
                    compression_risk.append({"page": key, "slide": new[0], "slots": overflow})
    return {
        "theme": reference.theme_id, "analysis": run.name,
        "expected": expected, "predicted": found, "hits": hits,
        "precision": hits / found if found else None, "recall": hits / expected,
        "fixed_text": fixed_text, "fixed_text_mistakes": mistaken,
        "slot_key_errors": key_errors, "intent_changes": intent_changes,
        "role_errors": role_errors, "body_order_errors": order_errors,
        "image_expected": image_expected, "image_predicted": image_predicted, "image_hits": image_hits,
        "image_false_positives": image_false_positives, "image_misses": image_misses, "image_reviews": image_reviews,
        "courses": courses, "compression_risk": compression_risk, "no_overlap": no_overlap,
        **{key: sum(c[key] for c in courses.values())
           for key in ("coverage_before", "coverage_after", "top3_overlap", "first_same")},
        "lost": lost, "changed": changed,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="在已完成的模板规划批次上对照人工主题和四门基准课")
    parser.add_argument("run", type=Path, help="分析批次目录")
    parser.add_argument("theme_dir", type=Path, help="包含原生模板和正式清单的基准主题目录")
    args = parser.parse_args()
    print(json.dumps(evaluate(args.run, args.theme_dir), ensure_ascii=False, indent=2))
