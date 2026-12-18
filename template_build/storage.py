import json
import re
from hashlib import file_digest, sha256
from pathlib import Path
from uuid import uuid4

PARSER_VERSION = "1.0"


def digest(path: Path) -> str:
    with path.open("rb") as file:
        return file_digest(file, "sha256").hexdigest()


def start(db, output, source, resume):
    """建立或定位解析任务，SQLite 仅记录索引，原稿与解析快照各存一份。"""
    db.execute("""CREATE TABLE IF NOT EXISTS tasks (
        task_id TEXT PRIMARY KEY, source_name TEXT, source_sha256 TEXT, parser_version TEXT,
        status TEXT, result_path TEXT, structure_sha256 TEXT, previews_sha256 TEXT, error TEXT,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP, updated_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
    if source is not None:
        if source.suffix.lower() != ".pptx" or not source.is_file():
            raise ValueError("请提供可读取的 .pptx 文件")
        task_id = uuid4().hex
        db.execute("""INSERT INTO tasks(task_id, source_name, source_sha256, parser_version, status, result_path)
                      VALUES (?, ?, ?, ?, 'parsing', ?)""",
                   (task_id, source.name, digest(source), PARSER_VERSION, task_id))
    else:
        task_id = resume
        if not re.fullmatch("[a-f0-9]{32}", task_id) or (output / task_id).resolve() != output.resolve() / task_id:
            raise ValueError("任务编号或目录无效")
    row = db.execute("SELECT * FROM tasks WHERE task_id=?", (task_id,)).fetchone()
    if not row:
        raise ValueError(f"任务 {task_id} 不存在")
    if row["parser_version"] != PARSER_VERSION:
        raise ValueError(f"任务 {task_id} 解析器版本不同，请新建任务")
    if resume:
        update(db, task_id, "parsing")
    return row


def update(db, task_id, status, error=None):
    db.execute("UPDATE tasks SET status=?, error=?, updated_at=CURRENT_TIMESTAMP WHERE task_id=?",
               (status, error, task_id))


def save_structure(db, folder, data):
    pending = folder / (".structure-" + uuid4().hex)
    raw = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode()
    pending.write_bytes(raw)
    pending.replace(folder / "structure.json")
    db.execute("UPDATE tasks SET structure_sha256=? WHERE task_id=?", (sha256(raw).hexdigest(), folder.name))
