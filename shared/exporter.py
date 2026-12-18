import json
import subprocess
from pathlib import Path


def page_request(page_id, sample, bindings, images, overrides, speaker_notes):
    """将单页槽位映射到样板的原生对象名，调用方负责来源与版本校验。"""
    slots = sample.slots
    image_keys = {k for k, slot in slots.items() if slot.type == "image"}
    missing = (bindings.keys() ^ (slots.keys() - image_keys)) | (images.keys() ^ image_keys)
    if missing:
        raise ValueError(f"{page_id} 槽位不匹配 {sorted(missing)}")
    if len({s.object_name for s in slots.values()}) != len(slots):
        raise ValueError(f"{page_id} 样板对象名重复")

    texts, tables, pictures, bold = {}, {}, {}, {}
    for key, slot in slots.items():
        name = slot.object_name
        if slot.type == "image":
            pictures[name] = images[key]
        elif slot.type == "table":
            rows = bindings[key]
            if (not isinstance(rows, list) or not rows or len(rows) > slot.rows
                    or any(not isinstance(row, list) or len(row) != slot.columns for row in rows)):
                raise ValueError(f"{page_id}.{key} 表格行列与样板不符")
            tables[name] = rows
        else:
            if not isinstance(bindings[key], str):
                raise ValueError(f"{page_id}.{key} 槽位需要文字")
            texts[name] = bindings[key]
    for key, phrase in overrides.items():
        if key not in slots or phrase not in texts.get(slots[key].object_name, ""):
            raise ValueError(f"{page_id}.{key} 强调内容不在文字中")
        bold[slots[key].object_name] = phrase
    return {"page_id": page_id, "source_slide": sample.source_slide, "texts": texts,
            "images": pictures, "tables": tables, "bold": bold, "speaker_notes": speaker_notes}


def write_pptx(request: dict, target: Path):
    result = subprocess.run(
        ["node", Path(__file__).with_name("automizer.js"), target.resolve()],
        input=json.dumps(request, ensure_ascii=False).encode("utf-8"),
        capture_output=True, timeout=120,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.decode("utf-8", errors="replace").strip())
