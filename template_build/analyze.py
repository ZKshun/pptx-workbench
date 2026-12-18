import argparse
import json
import os
import shlex
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from itertools import combinations
from pathlib import Path
from threading import Lock
from time import monotonic
from uuid import uuid4

from pptx import Presentation

from template_build.analyzer.agent import INTENTS, check_choices, check_page, compare_input, equivalent
from template_build.analyzer.context import comparison_groups, prepare, review_image_conflicts
from template_build.analyzer.intents import review_intents
from template_build.analyzer.runtime import configuration, load_task, request, save
from template_build.analyzer.selection import assemble, initial_decision


def _compare(groups, size, pool, records, folder, run, model, events):
    """大组先分批筛选，再交叉比较保留页。每个重复页只指向直接保留的代表页。"""
    decisions = {n: initial_decision(n, row) for n, row in records.items()}

    def compare(numbers):
        path = run / "comparisons" / ("-".join(map(str, numbers)) + ".json")
        inputs = {"pages": [compare_input(records[n]) for n in numbers]}
        images = {f"page:{n}": folder / records[n]["sample"]["preview"] for n in numbers}

        def check(raw):
            return {"decisions": check_choices(raw, numbers, records, size)}

        return request(model, "compare", path, inputs, images, check, events)["decisions"]

    def merge(batches):
        for choices in pool.map(compare, batches):
            for n, choice in choices.items():
                if decisions[n]["decision"] == "duplicate":
                    continue
                if choice["decision"] == "duplicate":
                    rep = choice["representative"]
                    earlier = [d for d in decisions.values() if d.get("representative") == n]
                    if decisions[rep]["decision"] != "candidate" or any(
                            not equivalent(records[d["slide_number"]], records[rep], size) for d in earlier):
                        continue
                    for d in earlier:
                        d.update(representative=rep, reason=f"原代表页 {n} 与第 {rep} 页可互换，逐项复核通过")
                decisions[n] = choice

    parts = [[g[i:i + 4] for i in range(0, len(g), 4)] if len(g) > 8 else [g] for g in groups]
    merge([block for group in parts for block in group if len(block) > 1])
    merge([[n for n in a + b if decisions[n]["decision"] == "candidate"]
           for group in parts for a, b in combinations(group, 2)])
    return decisions


def _plan(data, folder, run, model, workers, events, redo, source_sha):
    slides = data["slides"]
    # v1 会克隆备注正文首段的文字片段。旧快照只记录正文框是否存在。
    for slide, original in zip(slides, Presentation(folder / "source.pptx").slides, strict=True):
        if slide["has_notes_body"]:
            frame = original.notes_slide.notes_text_frame
            slide["notes_ready"] = bool(frame and frame.paragraphs and frame.paragraphs[0].runs)
    inputs = prepare(data, folder, run)

    def page(n):
        info, images, refs = inputs[n]
        filename = f"{n:02d}.json"

        def check(raw):
            return check_page(raw, slides[n - 1], refs, len(slides))

        return request(model, "page", run / "pages" / filename, info | {"intents": INTENTS},
                       images, check, events, redo=n in redo, correction=run / "corrections" / filename)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        numbers = range(1, len(slides) + 1)
        records = dict(zip(numbers, pool.map(page, numbers), strict=True))
        changed = review_image_conflicts(inputs, records)
        changed.update(review_intents(records, data["size_pt"], run, model, pool, events))
        for n in changed:
            path = run / "pages" / f"{n:02d}.json"
            save(path, json.loads(path.read_bytes()) | records[n])
        samples = [r["sample"] | {"similar_slides": r["analysis"]["similar_slides"]}
                   for r in records.values() if r["sample"]]
        groups = comparison_groups(data, samples)
        decisions = _compare(groups, data["size_pt"], pool, records, folder, run, model, events)
    plan, draft = assemble(folder, run, records, decisions, source_sha)
    plan["comparison_groups"] = groups
    return plan, draft


def analyze(task_id, model, *, output=Path("template_build/outputs"), resume=None, workers=3, redo=()):
    """从已校验的解析任务生成独立分析批次。未完成的批次不提供试填草稿。"""
    if workers < 1 or (redo and not resume):
        raise ValueError("并发数须为正整数，指定重新分析页码时必须提供 --resume")
    if not (output / "tasks.db").is_file():
        raise ValueError("未找到解析任务库")
    with closing(sqlite3.connect(output / "tasks.db", isolation_level=None)) as db:
        db.row_factory = sqlite3.Row
        folder, data, hashes = load_task(db, output, task_id)
        if any(n < 1 or n > len(data["slides"]) for n in redo):
            raise ValueError("重跑页码超出原稿范围")
        db.execute("""CREATE TABLE IF NOT EXISTS analyses (
            analysis_id TEXT PRIMARY KEY, task_id TEXT NOT NULL, status TEXT, error TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP, updated_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
        config = configuration(model, hashes)
        aid = resume or uuid4().hex
        run = folder / "analyses" / aid
        state = run / "run.json"
        if resume:
            row = db.execute("SELECT * FROM analyses WHERE analysis_id=? AND task_id=?", (aid, task_id)).fetchone()
            if not row or run.resolve() != folder.resolve() / "analyses" / aid:
                raise ValueError("分析批次与解析任务不匹配")
            for n in redo:
                if (run / "corrections" / f"{n:02d}.json").is_file():
                    raise ValueError(f"第 {n} 页有人工修正，请先移走修正文件")
            meta = json.loads(state.read_bytes())
            if meta["config"] != config:
                raise ValueError("原稿、预览、模型或提示词已变更，请新建分析批次")
        else:
            run.mkdir(parents=True)
            db.execute("INSERT INTO analyses(analysis_id, task_id) VALUES (?, ?)", (aid, task_id))
            meta = dict(analysis_id=aid, task_id=task_id, config=config, events=[], elapsed_seconds=0)
        start = monotonic()
        events = meta["events"]
        meta.update(status="running", workers=workers, error=None)
        lock = Lock()

        def record(event):
            with lock:
                events.append(event)
                save(state, meta)

        db.execute("UPDATE analyses SET status='running',error=NULL WHERE analysis_id=?", (aid,))
        plan_path = run / "plan.json"
        draft_path = run / "manifest.draft.json"
        try:
            save(state, meta)
            save(plan_path, dict(analysis_complete=False, ready_for_trial=False, pages=[]))
            draft_path.unlink(missing_ok=True)
            plan, draft = _plan(data, folder, run, model, workers, record, redo, hashes["source_sha256"])
            if load_task(db, output, task_id)[2] != hashes or configuration(model, hashes) != config:
                raise ValueError("分析过程中输入发生变化，请新建批次")
            if draft:
                save(draft_path, draft)
            save(plan_path, plan)
            meta["status"] = "completed"
        except Exception as exc:
            meta.update(status="failed", error=str(exc))
            raise RuntimeError(f"分析批次 {aid} 失败，{exc}") from exc
        finally:
            meta.update(calls=len(events), retries=sum(e["attempt"] > 1 for e in events),
                        elapsed_seconds=round(meta["elapsed_seconds"] + monotonic() - start, 3),
                        cost=None)
            save(state, meta)
            db.execute("""UPDATE analyses SET status=?,error=?,updated_at=CURRENT_TIMESTAMP
                          WHERE analysis_id=?""", (meta["status"], meta["error"], aid))
        return run


def _model(env_file):
    from src.llm.deepseek_flash import DeepSeekFlash

    if env_file is None:
        return DeepSeekFlash()
    name = "DEEPSEEK_API_KEY"
    for line in env_file.read_text(encoding="utf-8-sig").splitlines():
        field, sep, raw = line.partition("=")
        if sep and field.strip().removeprefix("export ").strip() == name:
            values = shlex.split(raw, comments=True)
            if len(values) != 1 or not values[0]:
                break
            previous = os.environ.get(name)
            os.environ[name] = values[0]
            try:
                return DeepSeekFlash()
            finally:
                if previous is None:
                    del os.environ[name]
                else:
                    os.environ[name] = previous
    raise ValueError("指定的配置文件缺少有效的 DEEPSEEK_API_KEY")


def main():
    parser = argparse.ArgumentParser(description="分析已解析的教学 PPTX，向模型发送精简对象与页面预览")
    parser.add_argument("task_id", help="第一阶段解析任务编号")
    parser.add_argument("--resume", help="继续指定的分析批次")
    parser.add_argument("--redo", type=int, nargs="+", default=[], help="重新调用模型的页码")
    parser.add_argument("--workers", type=int, default=3, help="并发模型调用数，默认 3")
    parser.add_argument("--env-file", type=Path, help="仅读取指定 .env 中的 DEEPSEEK_API_KEY")
    args = parser.parse_args()
    try:
        model = _model(args.env_file)
    except KeyError:
        parser.error("请先配置 DEEPSEEK_API_KEY，或用 --env-file 指定 .env")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    try:
        run = analyze(args.task_id, model, resume=args.resume, workers=args.workers, redo=args.redo)
    except (ValueError, RuntimeError, OSError, sqlite3.Error) as exc:
        parser.error(str(exc))
    plan = json.loads((run / "plan.json").read_bytes())
    count = sum(d["decision"] == "candidate" for d in plan["pages"])
    print(f"完成 {len(plan['pages'])} 页，{count} 页可试填，分析目录 {run}")


if __name__ == "__main__":
    main()
