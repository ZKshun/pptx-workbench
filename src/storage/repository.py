import json
import sqlite3
from contextlib import closing
from pathlib import Path


def save(output: Path, metadata, lesson, manifest, plan, pages) -> Path:
    """按运行编号保留完整的数据库记录与可直接对照的文件。"""
    folder = output / metadata["run_id"]
    folder.mkdir(parents=True)
    documents = {"model": metadata, "content": lesson.model_dump(exclude_defaults=True),
                 "manifest": manifest.model_dump(exclude_none=True), "design": plan.model_dump(),
                 "production": {"lesson_id": lesson.lesson_id, "lesson_version": lesson.version,
                                "pages": [p.model_dump() for p in pages]}}
    snapshots = {k: json.dumps(v, ensure_ascii=False, indent=2) + "\n" for k, v in documents.items()}
    with closing(sqlite3.connect(output / "workbench.db")) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS runs (
            run_id TEXT PRIMARY KEY, lesson_id TEXT, theme_id TEXT, model TEXT,
            metadata TEXT, content TEXT, manifest TEXT, design TEXT, production TEXT)""")
        db.execute("INSERT INTO runs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                   (metadata["run_id"], lesson.lesson_id, manifest.theme_id, metadata["parameters"]["model"],
                    snapshots["model"], snapshots["content"], snapshots["manifest"],
                    snapshots["design"], snapshots["production"]))
        for name, snapshot in snapshots.items():
            (folder / f"{name}.json").write_text(snapshot, encoding="utf-8")
    return folder
