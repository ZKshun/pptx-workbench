import json
import re
from hashlib import sha256
from pathlib import Path
from time import monotonic

from template_build import storage
from template_build.parse import _preview_digest

PROMPTS = Path(__file__).parent


def save(path, data):
    path.parent.mkdir(exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def load_task(db, output, task_id):
    if not re.fullmatch("[0-9a-f]{32}", task_id):
        raise ValueError("解析任务编号无效")
    folder = output / task_id
    row = db.execute("SELECT * FROM tasks WHERE task_id=?", (task_id,)).fetchone()
    if not row or row["status"] != "parsed" or row["parser_version"] != storage.PARSER_VERSION:
        raise ValueError("需要当前版本已完成的解析任务")
    if folder.resolve() != output.resolve() / task_id:
        raise ValueError("解析任务路径无效")
    hashes = {k: row[k] for k in ("source_sha256", "structure_sha256", "previews_sha256")}
    return folder, read_snapshot(folder, hashes), hashes


def read_snapshot(folder, hashes):
    snapshot = folder / "structure.json"
    if (storage.digest(folder / "source.pptx") != hashes["source_sha256"]
            or storage.digest(snapshot) != hashes["structure_sha256"]):
        raise ValueError("原稿或结构摘要不符，请先恢复解析任务")
    data = json.loads(snapshot.read_bytes())
    slides = data["slides"]
    if (not slides or any(s["slide_number"] != n or s["preview"] != f"previews/{n:02d}.png"
                          for n, s in enumerate(slides, 1))
            or _preview_digest(folder / "previews", len(slides)) != hashes["previews_sha256"]):
        raise ValueError("预览或页序异常，请先恢复解析任务")
    return data


def configuration(model, hashes):
    return dict(inputs=hashes, model=model.name, parameters=model.parameters,
                prompts={k: storage.digest(PROMPTS / (k + ".md")) for k in ("page", "intents", "compare")})


def request(model, kind, path, data, images, check, record, *, redo=False, correction=None):
    """缓存模型原始响应。复用时仍用当前规则检查，人工修正单独保存。"""
    inputs = [data, {k: storage.digest(p) for k, p in images.items()}]
    signature = sha256(json.dumps(inputs, ensure_ascii=False).encode()).hexdigest()
    previous = None
    if redo and path.is_file():
        path.replace(path.with_suffix(".previous"))
    if path.is_file():
        try:
            cached = json.loads(path.read_bytes())
            if cached["input_sha256"] == signature:
                previous = cached["response"]
        except (KeyError, ValueError, TypeError):
            pass
    if correction and correction.is_file():
        fix = json.loads(correction.read_bytes())
        if not previous or not isinstance(fix, dict) or not isinstance(fix.get("reason"), str) or not fix["reason"].strip():
            raise ValueError(f"{correction.name} 缺少原分析或修正理由")
        result = check(fix.get("analysis"))
        save(path, dict(response=previous, input_sha256=signature, correction=fix, **result))
        return result | {"correction": fix}
    if previous is not None:
        try:
            result = check(previous)
        except ValueError:
            pass
        else:
            save(path, dict(response=previous, input_sha256=signature, **result))
            return result
    prompt = PROMPTS / f"{kind}.md"
    image_bytes = sum(p.stat().st_size for p in images.values())
    for attempt in range(2):
        start = monotonic()
        event = dict(stage=kind, file=path.name, attempt=attempt + 1, image_bytes=image_bytes,
                     text_chars=len(json.dumps(data, ensure_ascii=False)))
        raw = None
        try:
            raw = model(prompt, data, images)
            result = check(raw)
            if kind == "page" and not attempt:
                for issue in result["analysis"]["issues"]:
                    if issue["source"] == "image_check":
                        raise ValueError(issue["problem"] + "，" + issue["action"])
        except (ValueError, KeyError, TypeError, OSError, RuntimeError) as exc:
            event["error"] = str(exc)[:600]
            if raw is not None:
                save(path.parent.parent / "rejected" / f"{kind}-{path.stem}-{attempt + 1}.json",
                     dict(input_sha256=signature, response=raw, error=event["error"]))
            if attempt:
                raise ValueError(f"{kind}/{path.name} 两次调用失败，{event['error']}") from exc
            data = data | {"retry_reason": event["error"]}
        else:
            save(path, dict(response=raw, input_sha256=signature, **result))
            return result
        finally:
            event["seconds"] = round(monotonic() - start, 3)
            record(event)
