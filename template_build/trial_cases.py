from math import ceil
from pathlib import Path
from unicodedata import east_asian_width

from src.schemas import Lesson, Manifest
from src.tools.templates import candidates, fits, image_fit


def _measure(value, slot):
    if slot.type == "table":
        return dict(rows=len(value), columns=len(value[0]))
    widths = [sum(2 if east_asian_width(c) in "WFA" else 1 for c in line) / 2
              for line in value.split("\n")]
    return dict(chars=len(value.replace("\n", "")), fullwidth_chars=sum(widths),
                estimated_lines=sum(max(1, ceil(w / slot.line_chars)) for w in widths),
                fill_ratio=round(sum(widths) / (slot.line_chars * slot.max_lines), 4),
                wrap="explicit" if len(widths) > 1 else "natural")


def _match(sample, lessons, preferred):
    theme = Manifest(theme_id="trial", version="1", name="试填", template_file="source.pptx",
                     samples=[sample])
    choices = []
    for folder, lesson in lessons:
        for page in lesson.pages:
            if preferred and preferred != (lesson.lesson_id, page.page_id):
                continue
            try:
                candidates(page, theme, lesson.assets)
            except ValueError as exc:
                if str(exc) != f"{page.page_id} 没有匹配的样板":
                    raise
                continue
            values = {}
            for section, body in zip(page.sections, (k for k in sample.slots if k.endswith("body")), strict=True):
                header = body.removesuffix("body") + "title" if body != "body" else "label"
                values[body] = "\n".join(section.points)
                if header in sample.slots:
                    values[header] = section.title
                else:
                    values[body] = section.title + "\n" + values[body]
            if not all(fits(v, sample.slots[k]) for k, v in values.items()):
                continue
            if not all(any(term in v for v in values.values()) for term in page.required_terms):
                continue
            fit = image_fit(page, sample, lesson.assets)
            loss = max((v.get("crop_fraction", 1 - v.get("slot_usage", 1)) for v in fit.values()), default=0)
            density = sum(abs(_measure(v, sample.slots[k])["fill_ratio"] - 0.5)
                          for k, v in values.items() if k.endswith("body"))
            values["title"] = page.title
            if page.table:
                values["table"] = page.table
            score = (sample.suitable_for.index(page.intent), loss,
                     bool(page.table and len(page.table) == sample.slots["table"].rows),
                     density, lesson.lesson_id, page.page_id)
            choices.append((score, folder, lesson, page, values))
    if preferred and not choices:
        raise ValueError(f"{sample.sample_id} 不适配指定课稿 {preferred}")
    return min(choices, key=lambda c: c[0], default=None)


def _probe(slot, index, limit):
    if slot.type == "table":
        rows = slot.rows if limit else max(1, slot.rows - 1)
        return [[f"项目{j + 1}" if not i else str(i * slot.columns + j)
                 for j in range(slot.columns)] for i in range(rows)]
    width = slot.line_chars if limit else ceil(slot.line_chars / 2)
    lines = slot.max_lines if limit else 1
    starts = ("", "请", "先", "请先", "分别", "试着", "独立", "逐一", "仔细", "分组", "依次",
              "请同学们", "结合本页信息，", "阅读材料后，", "联系生活经验，", "小组讨论结束后，请",
              "请用自己的话", "对照前后两次记录，", "在小组交流自己的看法之前，请",
              "参考前面两段材料的主要内容后，", "从同一问题的不同角度出发，", "阅读本页提示之后，请同学们")
    tasks = ("观察", "比较", "记录", "找规律", "谈收获", "圈出重点", "理清线索", "说明理由", "列出条件",
             "概括主要内容", "比较两种方法", "描述变化过程", "指出关键的不同", "给出一个生活实例",
             "用一句话写下结论", "检查还有哪些信息没有用到", "说明哪些证据支持你的判断",
             "提出一个可以检验自己想法的问题", "找出影响结果的条件并说明如何验证",
             "写下自己的发现，再用具体的例子说明原因", "记录最有说服力的证据并向同学说明理由")
    phrases = [a + b + "。" for b in tasks for a in starts if len(a + b) + 1 <= width]
    if not phrases:
        return "甲乙丙丁戊己庚辛壬癸"[index % 10] + "组"[:width - 1]
    target = min(ceil(width * 0.91), max(map(len, phrases)))
    phrases = [s for s in phrases if len(s) >= target]
    separator = "\n" if index % 2 else ""
    return separator.join(phrases[(index + n * 5) % len(phrases)] for n in range(lines))


def build_cases(samples, lessons_dir=Path("benchmarks/lessons"), *, preferred=None):
    """逐张锁定候选，选真实课程正常档，独立改变文字容量和图片适配。"""
    lessons = [(p.parent, Lesson.model_validate_json(p.read_bytes()))
               for p in sorted(lessons_dir.glob("*/content.json"))]
    cases = []
    for sample in samples:
        found = _match(sample, lessons, (preferred or {}).get(sample.sample_id))
        slots = sample.slots
        if found:
            _, folder, lesson, page, values = found
            media = [(folder, k, lesson.assets[k]) for k in page.asset_ids]
        else:
            media = [(folder, k, a) for folder, lesson in lessons for k, a in lesson.assets.items()]
            if len(media) < sample.required_image_count:
                media = [(p.parent, k, a) for p in sorted(Path("benchmarks/lessons").glob("*/content.json"))
                         for k, a in Lesson.model_validate_json(p.read_bytes()).assets.items()]
            values = {k: _probe(s, i, False) for i, (k, s) in enumerate(slots.items()) if s.type != "image"}
        assets, images, focus = {}, {}, {}
        keys = [k for k, slot in slots.items() if slot.type == "image"]
        if len(media) < len(keys):
            raise ValueError(f"{sample.sample_id} 独立试填图片不足")
        for k, (folder, asset_id, asset) in zip(keys, media):
            assets[k] = asset_id
            images[k] = dict(path=str(folder / asset.path), description=asset.description,
                             width=asset.width, height=asset.height, fit=asset.fit_mode)
            focus[k] = asset.visual_focus
        for kind in (["normal", "limit", "alternate"] if images else ["normal", "limit"]):
            bindings = values
            pictures = images
            if kind == "limit":
                bindings = {k: _probe(s, i, True) for i, (k, s) in enumerate(slots.items()) if s.type != "image"}
            if kind == "alternate":
                pictures = {k: v | {"fit": "contain" if v["fit"] == "cover" else "cover"}
                            for k, v in images.items()}
            measures = {k: _measure(v, slots[k]) for k, v in bindings.items()}
            untested = [] if found else ["缺真实教学案例"]
            if kind == "limit":
                untested.extend(k for k, m in measures.items() if m.get("fill_ratio", 1) < 0.85)
                if "table" in bindings:
                    untested.append("单元格最大字数")
            cases.append(dict(case_id=f"{sample.sample_id}-{kind}", kind=kind, sample_id=sample.sample_id,
                              source_slide=sample.source_slide, lesson_id=lesson.lesson_id if found else None,
                              lesson_version=lesson.version if found else None, page_id=page.page_id if found else None,
                              bindings=bindings, images=pictures, assets=assets, focus=focus, overrides={},
                              speaker_notes=page.speaker_notes if found else "独立模拟试填，需补充真实课稿。",
                              measures=measures, untested=untested))
    return cases
