from pydantic import PositiveInt

from template_build.analyzer.agent import INTENTS, IntentCheck, Record
from template_build.analyzer.manifest import supported_intents
from template_build.analyzer.runtime import request


class ReviewPage(Record):
    slide_number: PositiveInt
    intent_checks: list[IntentCheck]


class Review(Record):
    pages: list[ReviewPage]


def review_input(record, size):
    sample = record["sample"]
    slots = {}
    for slot in record["analysis"]["slots"]:
        key = slot["key"]
        obj = sample["slots"][key]
        position = record["refs"][slot["ref"]]["position_pt"]
        slots[key] = dict(position_pt=position, **{k: v for k, v in obj.items()
                                                  if k not in ("object_name", "content_guidance")})
    return dict(slide_number=sample["source_slide"], size_pt=size, section_count=sample["section_count"],
                required_image_count=sample["required_image_count"], slots=slots)


def review_intents(records, size, run, model, pool, events):
    """按 8 页盲审换填任务，保持原页用途的优先序，人工已修正的页面不自动追加。"""
    numbers = [n for n, r in records.items() if r["sample"] and not r.get("correction")]

    def structure(n):
        sample = records[n]["sample"]
        return sample["section_count"], sample["required_image_count"], "table" in sample["slots"]

    numbers.sort(key=structure)

    def batch(ids):
        path = run / "intents" / ("-".join(map(str, ids)) + ".json")
        data = dict(intents=INTENTS, pages=[review_input(records[n], size) for n in ids])

        def validate(raw):
            pages = Review.model_validate(raw).pages
            if sorted(p.slide_number for p in pages) != sorted(ids):
                raise ValueError("必须逐页复核且不得重复")
            result = {}
            for page in pages:
                n = page.slide_number
                checks = [item.model_dump() for item in page.intent_checks]
                slots = records[n]["sample"]["slots"]
                if any(c["intent"] not in INTENTS for c in checks):
                    raise ValueError(f"第 {n} 页用途超出用途词表")
                required = {k for k in slots if k.endswith(("body", "image")) or k == "table"}
                valid = supported_intents(checks, slots, slots)
                result[n] = [c for c in checks if c["intent"] in valid and required <= set(c["slots"])]
            return dict(review=result)

        return request(model, "intents", path, data, {}, validate, events)["review"]

    changed = set()
    for results in pool.map(batch, [numbers[i:i + 8] for i in range(0, len(numbers), 8)]):
        for n, checks in results.items():
            record = records[n]
            analysis = record["analysis"]
            for check in checks:
                if check["intent"] not in analysis["suitable_for"]:
                    analysis.setdefault("additional_intents", []).append(check)
                    analysis["suitable_for"].append(check["intent"])
                    changed.add(n)
            record["sample"]["suitable_for"] = analysis["suitable_for"]
    return changed
