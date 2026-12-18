from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, PositiveInt, StringConstraints

from template_build.analyzer.manifest import build_sample

INTENTS = "对比 导入 应用 总结 情境 探究 推理 数据 概念 步骤 目标 精读 练习 观察 辨析 迁移 过渡".split()
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Group(Record):
    refs: list[Text]
    reading_order: PositiveInt


class Binding(Record):
    ref: Text
    key: Text
    visual_role: Literal["title", "heading", "primary_focus", "supporting", "illustration", "data"]
    content_guidance: Text


class Review(Record):
    ref: Text
    reason: Text


class Fixed(Review):
    supports: list[Text] = []


class Issue(Record):
    ref: Text | None
    source: Text = "agent"
    blocks_trial: bool
    problem: Text
    action: Text


class ImageCheck(Review):
    keep_on_topic_change: bool | None


class IntentCheck(Record):
    intent: Text
    slots: list[Text]
    example: Text


class PageAnalysis(Record):
    slide_number: PositiveInt
    name: Text
    page_category: Text
    layout_type: Text
    style: Text
    image_checks: list[ImageCheck]
    intent_checks: list[IntentCheck]
    content_structure: Text
    groups: list[Group]
    slots: list[Binding]
    fixed: list[Fixed]
    review: list[Review]
    issues: list[Issue]
    limitations: list[Text]
    trial_checks: list[Text]
    similar_slides: list[PositiveInt] = []
    exclude_reason: str = ""


class Choice(Record):
    slide_number: PositiveInt
    decision: Literal["candidate", "duplicate"]
    reason: Text
    representative: PositiveInt | None = None


class Comparison(Record):
    pages: list[Choice]


def _group_slots(analysis):
    # 全页标题、装饰和未决项不参与教学分组，原始判断保留在 response。
    outside = {s["ref"] for s in analysis["slots"] if s["key"] == "title"}
    outside.update(o["ref"] for k in ("fixed", "review") for o in analysis[k])
    for group in analysis["groups"]:
        group["refs"] = [r for r in group["refs"] if r not in outside]
    # v1 的 section_count 只统计正文组，独立表格和共用图不增加组数。
    slots = analysis["slots"]
    bodies = [s["key"] for s in slots if s["key"].endswith("body")]
    if bodies == ["item1_body", "item2_body"] and len(analysis["groups"]) == 2:
        aliases = {}
        for slot in slots:
            prefix, _, part = slot["key"].partition("_")
            if prefix in ("item1", "item2") and part in ("title", "body", "image"):
                aliases[slot["key"]] = ("left_" if prefix == "item1" else "right_") + part
                slot["key"] = aliases[slot["key"]]
        for check in analysis["intent_checks"]:
            check["slots"] = [aliases.get(k, k) for k in check["slots"]]
    if bodies == ["body"]:
        groups = analysis["groups"]
        if not groups:
            groups.append({"refs": [s["ref"] for s in slots if s["key"] in ("label", "body")],
                           "reading_order": 1})
        elif len(groups) == 2 and [g["reading_order"] for g in groups] == [1, 2]:
            media = {s["ref"] for s in slots if s["key"] in ("image", "table")}
            body = next(s["ref"] for s in slots if s["key"] == "body")
            for i, group in enumerate(groups):
                other = groups[1 - i]
                if (len(group["refs"]) == 1 and group["refs"][0] in media
                        and body in other["refs"] and group["refs"][0] not in other["refs"]):
                    analysis["groups"] = [dict(refs=other["refs"], reading_order=1)]
                    break


def _check_images(analysis, refs):
    images = {r for r, obj in refs.items() if obj["type"] == "image"}
    if sorted(c["ref"] for c in analysis["image_checks"]) != sorted(images):
        raise ValueError(f"image_checks 必须逐项且仅覆盖顶层图片 {sorted(images)}")
    assigned = {s["ref"]: k for k in ("slots", "fixed", "review") for s in analysis[k]}
    for check in analysis["image_checks"]:
        ref, keep = check["ref"], check["keep_on_topic_change"]
        if assigned.get(ref) == "review" or (keep is not None and (assigned.get(ref) == "fixed") == keep):
            continue
        analysis["issues"].append(dict(ref=ref, source="image_check", blocks_trial=True,
                                       problem=f"图片 {ref} 换课保留判断与对象去向不一致或未决",
                                       action="复核换课后是否保留，不能确定时将对象放入 review"))


def check_page(raw, slide, refs, count):
    analysis = PageAnalysis.model_validate(raw).model_dump()
    n = slide["slide_number"]
    if any(v == n or v > count for v in analysis["similar_slides"]):
        raise ValueError("相似页必须是课件中的其他页面")
    if any(c["intent"] not in INTENTS for c in analysis["intent_checks"]):
        raise ValueError("intent_checks 只能使用给定用途词")
    _group_slots(analysis)
    _check_images(analysis, refs)
    sample, issues = build_sample(slide, analysis, refs)
    analysis["issues"].extend(issues)
    return {"analysis": analysis, "sample": sample,
            "refs": {k: {key: o[key] for key in ("id", "name", "group_path", "position_pt")} for k, o in refs.items()}}


def compare_input(record):
    analysis = record["analysis"]
    summary = {k: analysis[k] for k in ("slide_number", "name", "page_category", "layout_type", "style",
                                         "content_structure", "suitable_for", "groups", "limitations",
                                         "fixed", "trial_checks", "issues")}
    summary["slots"] = []
    for slot in analysis["slots"]:
        params = record["sample"]["slots"][slot["key"]]
        position = record["refs"][slot["ref"]]["position_pt"]
        summary["slots"].append(slot | {"position_pt": position} |
                                {k: v for k, v in params.items() if k != "object_name"})
    return summary


def equivalent(page, other, size):
    a, b = page["sample"], other["sample"]
    if a["section_count"] != b["section_count"]:
        return False
    for rank, intent in enumerate(a["suitable_for"]):
        if intent not in b["suitable_for"][:rank + 1]:
            return False
    if page["analysis"]["page_category"] != other["analysis"]["page_category"]:
        return False
    def features(record):
        result = {}
        for slot in record["analysis"]["slots"]:
            key = slot["key"]
            params = record["sample"]["slots"][key]
            geometry = record["refs"][slot["ref"]]["position_pt"]
            result[key] = (geometry, {k: v for k, v in params.items() if k not in ("object_name", "content_guidance")})
        return result

    old, new = features(page), features(other)
    if old.keys() != new.keys():
        return False
    for key, (box, params) in old.items():
        target, replacement = new[key]
        if params != replacement or any(abs(x - y) > 0.04 * dim for x, y, dim in zip(box, target, size * 2)):
            return False
    return True


def check_choices(raw, numbers, records, size):
    """代表页必须直接保留，模型也不能合并容量、角色或素材要求不同的版式。"""
    choices = Comparison.model_validate(raw).pages
    if sorted(c.slide_number for c in choices) != sorted(numbers):
        raise ValueError("比较结果必须覆盖本组每页且不能重复")
    kept = {c.slide_number for c in choices if c.decision == "candidate"}
    decisions = {}
    for choice in choices:
        n, rep = choice.slide_number, choice.representative
        if n in kept:
            if rep is not None:
                raise ValueError("保留页不能指向代表页")
        elif rep not in kept:
            raise ValueError("重复页必须指向本组直接保留的代表页")
        elif not equivalent(records[n], records[rep], size):
            choice.decision, choice.representative = "candidate", None
            choice.reason = f"第 {rep} 页用途、布局、视觉角色或槽位规格不能完全覆盖本页"
        decisions[n] = choice.model_dump(exclude_none=True)
    return decisions
