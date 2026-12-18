import argparse
import json
import re
import sqlite3
from collections import Counter
from contextlib import closing
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from uuid import uuid4

import pypdfium2 as pdf
from PIL import Image
from pptx import Presentation

from shared import exporter, render
from src.schemas import Manifest
from template_build import trial_cases, trial_checks, trial_visual
from template_build.analyzer.runtime import load_task, save
from template_build.parse import _preview_digest
from template_build.storage import digest


def _read(path):
    return json.loads(path.read_bytes())


def _inputs(db, output, task, aid, selected):
    """只使用当前原稿的完整分析，并交叉检查决策、候选清单及原始对象。"""
    folder, data, hashes = load_task(db, output, task)
    analysis = folder / "analyses" / aid
    row = db.execute("SELECT status FROM analyses WHERE task_id=? AND analysis_id=?", (task, aid)).fetchone()
    if not row or row[0] != "completed" or analysis.resolve() != folder.resolve() / "analyses" / aid:
        raise ValueError("分析批次不属于当前任务或尚未完成")
    meta = _read(analysis / "run.json")
    plan = _read(analysis / "plan.json")
    if (meta["status"] != "completed" or (meta["task_id"], meta["analysis_id"]) != (task, aid)
            or meta["config"]["inputs"] != hashes or not plan["analysis_complete"] or not plan["ready_for_trial"]):
        raise ValueError("分析快照与原稿不符或没有可试填样板")
    manifest = Manifest.model_validate_json((analysis / "manifest.draft.json").read_bytes())
    slides = data["slides"]
    numbers = [p["slide_number"] for p in plan["pages"] if p["decision"] == "candidate"]
    by_id = {s.sample_id: s for s in manifest.samples}
    if (manifest.template_file != "source.pptx" or manifest.version != aid or manifest.theme_id != f"draft-{task}"
            or len(by_id) != len(manifest.samples) or [s.source_slide for s in manifest.samples] != numbers
            or [p["slide_number"] for p in plan["pages"]] != list(range(1, len(slides) + 1))):
        raise ValueError("清单中的样板与分析决策或原稿页序不一致")
    if set(selected) - by_id.keys():
        raise ValueError("指定样板不在当前候选清单")
    samples = [s for s in manifest.samples if not selected or s.sample_id in selected]
    sources = [analysis / "manifest.draft.json", analysis / "plan.json", analysis / "run.json"]
    rows = {}
    deck = Presentation(folder / "source.pptx")
    for sample in samples:
        n = sample.source_slide
        slide = slides[n - 1]
        path = analysis / "pages" / f"{n:02d}.json"
        record = _read(path)
        sources.append(path)
        if (record["sample"] != sample.model_dump(mode="json", exclude_none=True)
                or list(sample.slots) != list(record["sample"]["slots"])
                or sample.preview != slide["preview"] or record["analysis"]["slide_number"] != n):
            raise ValueError(f"第 {n} 页清单与分析记录不一致")
        rows[sample.sample_id] = dict(sample_id=sample.sample_id, source_slide=n,
                                      source_preview="../../../../" + sample.preview,
                                      trial_checks=record["analysis"]["trial_checks"],
                                      limitations=record["analysis"]["limitations"], cases=[])
        original = deck.slides[n - 1]
        frame = original.notes_slide.notes_text_frame if original.has_notes_slide else None
        if not frame or not frame.paragraphs[0].runs:
            raise ValueError(f"第 {n} 页缺少可写的原生备注")
        counts = Counter(o["name"] for o in slide["elements"])
        objects = {o["name"]: o for o in slide["elements"]}
        refs = {r["key"]: record["refs"][r["ref"]] for r in record["analysis"]["slots"]}
        for key, slot in sample.slots.items():
            obj = objects.get(slot.object_name)
            if (not obj or counts[slot.object_name] != 1 or obj["type"] != slot.type or obj["group_path"]
                    or refs[key]["id"] != obj["id"] or refs[key]["name"] != slot.object_name):
                raise ValueError(f"{sample.sample_id}.{key} 原生对象无法唯一定位")
    return analysis, data, samples, hashes, sources, rows


def _versions(cases, sources, lessons_dir):
    files = [*sources, *sorted(lessons_dir.glob("*/content.json"))]
    files.extend(Path(img["path"]) for c in cases for img in c["images"].values())
    tools = [Path(__file__), Path(exporter.__file__), Path(exporter.__file__).with_name("automizer.js"),
             Path(render.__file__), Path(trial_cases.__file__), Path(trial_checks.__file__),
             Path(trial_visual.__file__), Path("src/tools/templates.py"), Path("package-lock.json"),
             Path("docker/libreoffice/Dockerfile"), Path("docker/libreoffice/30-workbench.conf")]
    return dict(pptx=version("python-pptx"), files={str(path): digest(path) for path in dict.fromkeys(files)},
                tools={path.name: digest(path) for path in tools}, pdfium=str(pdf.PDFIUM_INFO),
                automizer=_read(Path("node_modules/pptx-automizer/package.json"))["version"])


def _requests(samples, cases):
    by_id = {s.sample_id: s for s in samples}
    pages = []
    checked = set()
    for c in cases:
        sample = by_id[c["sample_id"]]
        for image in c["images"].values():
            item = (image["path"], image["width"], image["height"])
            if item not in checked:
                with Image.open(item[0]) as asset:
                    if asset.size != item[1:]:
                        raise ValueError(f"{c['case_id']} 图片与声明尺寸不符")
                checked.add(item)
        pages.append(exporter.page_request(c["case_id"], sample, c["bindings"], c["images"],
                                           c["overrides"], c["speaker_notes"]))
    return pages


def _report(document, previews, samples, data, cases, native, by_id):
    sample_map = {s.sample_id: s for s in samples}
    for index, (case, checks) in enumerate(zip(cases, native, strict=True)):
        sample = sample_map[case["sample_id"]]
        slide = data["slides"][sample.source_slide - 1]
        png = previews / f"{index + 1:02d}.png"
        with closing(document[index]) as page:
            result = trial_visual.inspect_page(page, png, slide, data["size_pt"], sample, case, checks)
        result.update(output_slide=index + 1, lesson_id=case["lesson_id"], page_id=case["page_id"],
                      untested=case["untested"])
        by_id[sample.sample_id]["cases"].append(result)
    for row in by_id.values():
        statuses = {i["status"] for c in row["cases"] for i in c["issues"]}
        row["status"] = "blocked" if "blocked" in statuses else "review" if statuses else "pass"
        row["priority"] = any(stat.get("priority") for c in row["cases"] for stat in c["slots"].values())
    counts = Counter(s["status"] for s in by_id.values())
    order = sorted(by_id.values(), key=lambda r: (("blocked", "review", "pass").index(r["status"]), not r["priority"]))
    return dict(page_count=len(cases), review_order=[r["sample_id"] for r in order],
                counts={k: counts[k] for k in ("pass", "review", "blocked")},
                samples=list(by_id.values()))


def trial(task, aid, *, output=Path("template_build/outputs"), lessons_dir=Path("benchmarks/lessons"),
          samples=(), resume=None, preferred=None):
    """每次复测新建批次。恢复批次时先检查所有输入，只复用完整且校验通过的文件。"""
    if not (output / "tasks.db").is_file() or not re.fullmatch("[0-9a-f]{32}", aid):
        raise ValueError("任务库或分析编号无效")
    with closing(sqlite3.connect(output / "tasks.db", isolation_level=None)) as db:
        db.row_factory = sqlite3.Row
        db.execute("""CREATE TABLE IF NOT EXISTS trials (
            trial_id TEXT PRIMARY KEY, analysis_id TEXT NOT NULL, status TEXT, error TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP, updated_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
        previous = None
        if resume:
            row = db.execute("SELECT * FROM trials WHERE trial_id=? AND analysis_id=?", (resume, aid)).fetchone()
            if not row or not re.fullmatch("[0-9a-f]{32}", resume) or not re.fullmatch("[0-9a-f]{32}", task):
                raise ValueError("试填批次与分析编号不匹配")
            previous = _read(output / task / "analyses" / aid / "trials" / resume / "run.json")
            if not samples:
                samples = previous["selected"]
            if preferred is None:
                preferred = {k: tuple(v) for k, v in previous["preferred"].items()}
        selected = sorted(set(samples))
        analysis, data, targets, hashes, sources, rows = _inputs(db, output, task, aid, selected)
        if set(preferred or {}) - {s.sample_id for s in targets}:
            raise ValueError("指定来源不属于此次试填范围")
        cases = trial_cases.build_cases(targets, lessons_dir, preferred=preferred)
        pages = _requests(targets, cases)
        versions = _versions(cases, sources, lessons_dir)
        config = dict(original=hashes, **versions)
        tid = resume or uuid4().hex
        run = analysis / "trials" / tid
        state = run / "run.json"
        target = run / "trial.pptx"
        if previous:
            meta = previous
            if ((meta["task_id"], meta["analysis_id"], meta["trial_id"]) != (task, aid, tid)
                    or config != meta["config"] or selected != meta["selected"] or _read(run / "cases.json") != cases
                    or digest(run / "cases.json") != meta["cases_sha256"]):
                raise ValueError("试填输入、工具或案例已变化，请新建批次")
            if meta["status"] == "completed":
                if (digest(target) != meta["deck_sha256"] or digest(run / "report.json") != meta["report_sha256"]
                        or digest(run / "native.json") != meta["native_sha256"]
                        or _preview_digest(run / "previews", len(cases)) != meta["previews_sha256"]):
                    raise ValueError("已完成的试填产物被修改，请新建批次")
                return run
        else:
            run.mkdir(parents=True)
            meta = dict(task_id=task, analysis_id=aid, trial_id=tid, config=config, selected=selected, preferred=preferred or {},
                        elapsed_seconds=0, sample_count=len(targets), page_count=len(cases))
            save(run / "cases.json", cases)
            meta["cases_sha256"] = digest(run / "cases.json")
            db.execute("INSERT INTO trials(trial_id,analysis_id) VALUES (?,?)", (tid, aid))
        started = monotonic()
        db.execute("UPDATE trials SET status='running',error=NULL WHERE trial_id=?", (tid,))
        meta.update(status="running", error=None, stage="写入 PPTX")
        try:
            save(state, meta)
            source = analysis.parent.parent / "source.pptx"
            with TemporaryDirectory(prefix=".stage-", dir=run) as tmp:
                staging = Path(tmp)
                if not target.is_file() or digest(target) != meta.get("deck_sha256"):
                    request = dict(template=str(source.resolve()), title="教学样板试填", pages=pages)
                    exporter.write_pptx(request, staging / target.name)
                    (staging / target.name).replace(target)
                    meta["deck_sha256"] = digest(target)
                meta["stage"] = "回读原生对象"
                save(state, meta)
                native = trial_checks.check_native(source, target, pages)
                save(run / "native.json", {c["case_id"]: issues for c, issues in zip(cases, native, strict=True)})
                meta["native_sha256"] = digest(run / "native.json")
                meta["stage"] = "渲染与核对"
                save(state, meta)
                previews = staging / "previews"
                with pdf.PdfDocument(render.convert_to_pdf(target, include_hidden=True)) as document:
                    render.render_pdf(document, len(pages), previews)
                    report = _report(document, previews, targets, data, cases, native, rows)
                images_hash = _preview_digest(previews, len(cases), verify=True)
                if not images_hash:
                    raise ValueError("试填预览缺失或尺寸不符")
                meta["stage"] = "核验输入与保存报告"
                if (load_task(db, output, task)[2] != hashes or _versions(cases, sources, lessons_dir) != versions
                        or digest(target) != meta["deck_sha256"] or digest(run / "cases.json") != meta["cases_sha256"]
                        or digest(run / "native.json") != meta["native_sha256"]):
                    raise ValueError("运行过程中输入或输出已更改，请新建批次")
                report.update(task_id=task, analysis_id=aid, trial_id=tid, partial=bool(selected))
                save(staging / "report.json", report)
                if (run / "previews").exists():
                    (run / "previews").rename(staging / "old")
                previews.rename(run / "previews")
                (staging / "report.json").replace(run / "report.json")
                meta.update(status="completed", stage="完成", previews_sha256=images_hash,
                            report_sha256=digest(run / "report.json"))
        except Exception as exc:
            meta.update(status="failed", error=str(exc))
            raise RuntimeError(f"试填批次 {tid} 在{meta['stage']}时失败，{exc}") from exc
        finally:
            meta["elapsed_seconds"] = round(meta["elapsed_seconds"] + monotonic() - started, 3)
            save(state, meta)
            db.execute("UPDATE trials SET status=?,error=?,updated_at=CURRENT_TIMESTAMP WHERE trial_id=?",
                       (meta["status"], meta["error"], tid))
        return run


def main():
    parser = argparse.ArgumentParser(description="试填已完成分析中的候选样板，检查原生对象和渲染结果")
    parser.add_argument("task_id")
    parser.add_argument("analysis_id")
    parser.add_argument("--samples", nargs="+", default=[], help="仅检查指定样板，例如 s013 s019")
    parser.add_argument("--resume", help="继续指定的试填批次")
    parser.add_argument("--case", action="append", nargs=3, metavar=("样板", "课程", "页码"),
                        help="为指定样板选用真实案例，例如 --case s013 chinese p08")
    args = parser.parse_args()
    preferred = {s: (l, p) for s, l, p in args.case} if args.case else None
    try:
        run = trial(args.task_id, args.analysis_id, samples=args.samples, resume=args.resume, preferred=preferred)
    except (OSError, KeyError, ValueError, RuntimeError, sqlite3.Error) as exc:
        parser.error(str(exc))
    report = _read(run / "report.json")
    counts = report["counts"]
    print(f"{len(report['samples'])} 张样板，{report['page_count']} 页，自动检查通过 {counts['pass']}，"
          f"待复核 {counts['review']}，阻断 {counts['blocked']}。结果目录 {run}")


if __name__ == "__main__":
    main()
