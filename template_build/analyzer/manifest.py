from collections import Counter
from math import floor

from src.schemas import Sample


def _check_refs(analysis, refs):
    assigned = [obj["ref"] for key in ("slots", "fixed", "review") for obj in analysis[key]]
    counts = Counter(assigned)
    if counts != Counter(refs.keys()):
        missing = {r: o["type"] for r, o in refs.items() if not counts[r]}
        extra = sorted(r for r, count in counts.items() if count > 1 or r not in refs)
        raise ValueError(f"slots、fixed、review 必须各对象恰好归类一次，遗漏 {missing}，重复或不存在 {extra}。"
                         "image_checks 只记录依据，需更换的可编辑图片仍须在 slots 中登记图槽")
    bindings = {s["key"]: s["ref"] for s in analysis["slots"]}
    if len(bindings) != len(analysis["slots"]):
        raise ValueError("同页槽位键不能重复")
    if any(i.get("ref") is not None and i["ref"] not in refs for i in analysis["issues"]):
        raise ValueError("问题引用了不存在的对象")
    if any(r not in bindings.values() for obj in analysis["fixed"] for r in obj.get("supports", [])):
        raise ValueError("固定对象只能依附有效槽位")
    groups = analysis["groups"]
    grouped = [r for group in groups for r in group["refs"]]
    if len(set(grouped)) != len(grouped) or not set(grouped) <= set(bindings.values()) - {bindings.get("title")}:
        raise ValueError("组内只能引用可替换内容一次，页面标题、共享对象请放在组外")
    if [g["reading_order"] for g in groups] != list(range(1, len(groups) + 1)):
        raise ValueError("内容组必须从 1 开始按阅读顺序排列")
    return bindings


def _styled(obj):
    if not obj.get("has_first_run") or (obj["font_size"] or 0) <= 0:
        return False
    runs = [r for p in obj["paragraphs"] for r in p["runs"]]
    style = runs[0] | {"text": ""}
    return all("math_tokens" not in r and (r | {"text": ""}) == style for r in runs)


def _capacity(obj):
    if not obj["position_pt"] or min(obj["position_pt"][2:]) <= 0:
        raise ValueError("对象坐标或尺寸不可用")
    width, height = obj["position_pt"][2:]
    if obj["type"] == "image":
        return dict(width_pt=width, height_pt=height, aspect_ratio=round(width / height, 6))
    if obj["type"] == "table":
        rows, cols, cells = obj["rows"], obj["columns"], obj["cells"]
        if (not rows or not cols or len(cells) != rows or any(len(row) != cols for row in cells)
                or any(c["merge"] or not _styled(c) for row in cells for c in row)):
            raise ValueError("表格行列不齐、存在合并单元格或文字样式不可复用")
        return dict(rows=rows, columns=cols)

    margins = obj["margins_pt"]
    if not _styled(obj) or not {"lIns", "rIns", "tIns", "bIns"} <= margins.keys():
        raise ValueError("首段、字号、边距不明确或含多种文字样式")
    size = obj["font_size"]
    width -= margins["lIns"] + margins["rIns"]
    height -= margins["tIns"] + margins["bIns"]
    chars = floor(width * 70 / 72 / size)
    if chars < 1 or height < size:
        raise ValueError("文本净尺寸不足以容纳一行文字")
    return dict(font_size=size, line_chars=chars, max_lines=max(1, floor(height / (1.5 * size))))


def _check_order(slots, groups, refs):
    prefixes = {1: [""], 2: ["left_", "right_"]}.get(len(groups))
    if prefixes is None:
        prefixes = [f"item{i + 1}_" for i in range(len(groups))]
    keys = {"title", "image", "left_image", "right_image", "table"}
    for prefix in prefixes:
        keys.update({prefix + "body", prefix + "title" if prefix else "label"})
    if slots.keys() - keys:
        raise ValueError(f"槽位键不符合分组约定 {sorted(slots.keys() - keys)}")
    if [k for k in slots if k.endswith("body")] != [p + "body" for p in prefixes]:
        raise ValueError("每组应按阅读顺序登记恰好一个正文槽")
    grouped = {ref: i for i, group in enumerate(groups) for ref in group["refs"]}
    for i, prefix in enumerate(prefixes):
        if grouped.get(slots[prefix + "body"]) != i:
            raise ValueError("正文槽与内容组次序不符")
        for suffix in ("title", "image"):
            ref = slots.get(prefix + suffix)
            if prefix and ref is not None and grouped.get(ref) != i:
                raise ValueError("标题或图片归入错误的内容组")
    images = [k for k in slots if k.endswith("image")]
    if images not in ([], ["image"], ["left_image", "right_image"]):
        raise ValueError("单图使用 image，双图按 left_image、right_image 顺序登记")
    for key in ("title", "body", "image"):
        left, right = slots.get("left_" + key), slots.get("right_" + key)
        if left and right:
            x, _, width, _ = refs[right]["position_pt"]
            if refs[left]["position_pt"][0] >= x + width:
                raise ValueError(f"{key} 的左右槽位指向了相反的原生区域")


def supported_intents(checks, slots, bindings):
    ordered = []
    for check in checks:
        intent, keys = check["intent"], check["slots"]
        if set(keys) - bindings.keys():
            raise ValueError(f"{intent} 的依据只能引用当前 slots 的 key，不能使用原生 ref")
        if set(keys) - slots.keys() or intent in ordered or not any(k.endswith("body") for k in keys):
            continue
        if intent == "数据" and "table" not in keys:
            continue
        ordered.append(intent)
    return ordered


def build_sample(slide: dict, analysis: dict, refs: dict[str, dict]) -> tuple[dict | None, list[dict]]:
    """响应引用失效时交给 Agent 重试，原生对象无法可靠替换时交给人工复核。"""
    number = slide["slide_number"]
    if analysis["slide_number"] != number:
        raise ValueError("分析结果页码与原页不符")
    native = {o["id"]: o for o in slide["elements"]}
    if len(native) != len(refs) or native != {o["id"]: o for o in refs.values()}:
        raise ValueError("临时编号与原稿对象映射不一致")
    bindings = _check_refs(analysis, refs)
    issues = []

    def block(ref, problem, action):
        issues.append(dict(ref=ref, source="native", problem=problem, action=action, blocks_trial=True))

    if not slide["has_notes_body"]:
        block(None, "缺少讲者备注正文框", "在候选副本补齐后复测")
    elif slide.get("notes_ready") is False:
        block(None, "讲者备注正文首段缺少可复制的文字片段", "在候选副本中补齐备注文字样式")
    if slide["has_animation"]:
        block(None, "包含动画时间轴", "核实编辑后的内容和动画是否匹配")
    for ref, obj in refs.items():
        if obj["type"] not in ("text", "image", "table", "shape"):
            block(ref, f"复杂对象 {obj['type']}", "对照原稿确认显示效果与可编辑性")
        elif obj["type"] == "image" and not obj.get("media"):
            block(ref, "图片未内嵌或引用缺失", "确认原生图片可读并在候选副本中嵌入")
        elif "placeholder" in obj and obj["type"] == "text" and not obj["text"].strip():
            block(ref, "页内空文字占位符", "确认该对象应清理还是补充样式")
        elif obj["type"] == "table" and ref not in bindings.values():
            block(ref, "表格未纳入替换", "复核表格中的数据、公式与残留风险")

    slots = {}
    roles = {"title": ("title",), "image": ("illustration",), "table": ("data",),
             "text": ("heading", "supporting", "primary_focus")}
    names = Counter(o["name"] for o in slide["elements"])
    for slot in analysis["slots"]:
        ref, key, role = slot["ref"], slot["key"], slot["visual_role"]
        obj = refs[ref]
        name, kind = obj["name"], obj["type"]
        if obj["id"] is None or obj["group_path"] or not name.strip() or name != name.strip() or names[name] != 1:
            if kind == "image":
                issues.append(dict(ref=ref, source="image_check", blocks_trial=True,
                                   problem=f"图片 {ref} 无法唯一定位",
                                   action="请将该图放入 review，核对原生对象，不能直接改判固定"))
            else:
                block(ref, "替换对象缺少唯一的页内定位", "在副本中核实原名、重名或组内对象")
            continue
        if kind not in ("text", "image", "table"):
            if kind == "shape":
                block(ref, "形状没有可替换的原生内容", "核实是否为固定装饰")
            continue
        expected = "image" if key.endswith("image") else "table" if key == "table" else "text"
        if kind != expected or role not in roles["title" if key == "title" else kind]:
            raise ValueError(f"{ref} 的槽位键或视觉角色与原生类型不符")
        try:
            params = _capacity(obj)
        except ValueError as error:
            block(ref, str(error), "检查原生对象或整理候选副本后复测")
            continue
        slots[key] = dict(object_name=name, type=kind, visual_role=role,
                          content_guidance=slot["content_guidance"], **params)

    analysis["suitable_for"] = supported_intents(analysis["intent_checks"], slots, bindings)
    if (issues or analysis["review"] or analysis.get("exclude_reason")
            or any(i["blocks_trial"] for i in analysis["issues"])):
        return None, issues
    groups = analysis["groups"]
    if "title" not in slots or not groups or not any(k.endswith("body") for k in slots):
        block(None, "缺少标题或有效正文组", "核对教学内容和可替换文本框")
    elif "table" in slots and "label" not in slots:
        block(None, "缺少表题 label", "核实表题对象")
    if issues:
        return None, issues

    _check_order(bindings, groups, refs)
    if not analysis["suitable_for"]:
        block(None, "缺少可验证的教学用途", "为换填任务提供正文槽位，数据任务还需可编辑表格")
        return None, issues
    types = [s["type"] for s in slots.values()]
    sample = Sample(sample_id=f"s{number:03d}", source_slide=number, preview=slide["preview"],
                    name=analysis["name"], content_structure=analysis["content_structure"],
                    suitable_for=analysis["suitable_for"], section_count=len(groups),
                    supported_elements=sorted(set(types)), required_image_count=types.count("image"), slots=slots)
    return sample.model_dump(mode="json", exclude_none=True), issues
