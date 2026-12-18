import argparse
import json
import shutil
import sqlite3
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from PIL import Image

from shared.render import render
from template_build import storage
from template_build.extract import extract


def _preview_digest(previews, count, *, verify=False):
    expected = {f"{i:02d}.png" for i in range(1, count + 1)}
    if not previews.is_dir() or {p.name for p in previews.iterdir()} != expected:
        return None
    digest = sha256()
    try:
        for name in sorted(expected):
            path = previews / name
            if verify:
                with Image.open(path) as png:
                    if png.format != "PNG" or png.width != 1600:
                        return None
                    png.load()
            digest.update(storage.digest(path).encode())
    except OSError:
        return None
    return digest.hexdigest()


def _render(folder, count):
    """先在空目录完成渲染和逐张解码，再交付整套预览。"""
    staging = folder / (".render-" + uuid4().hex)
    staging.mkdir()
    try:
        copy = staging / "source.pptx"
        shutil.copyfile(folder / "source.pptx", copy)
        images = render(copy, count, include_hidden=True)
        digest = _preview_digest(images, count, verify=True)
        if not digest:
            raise ValueError("预览图缺失或格式错误")
        target = folder / "previews"
        previous = staging / "previous"
        if target.exists():
            target.rename(previous)
        try:
            images.rename(target)
            return digest
        except OSError:
            if previous.exists():
                previous.rename(target)
            raise
    finally:
        shutil.rmtree(staging)


def parse(source: Path | None = None, *, resume: str | None = None,
          output: Path = Path("template_build/outputs")) -> Path:
    """按任务恢复已验证的结构和预览，两个步骤都完成后才标记成功。"""
    if (source is None) == (resume is None):
        raise ValueError("请指定原稿或待恢复的任务编号，二选一")
    output.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(output / "tasks.db", isolation_level=None)) as db:
        db.row_factory = sqlite3.Row
        task = storage.start(db, output, source, resume)
        folder = output / task["task_id"]
        original = folder / "source.pptx"
        stage = "保存及核对原稿"
        try:
            if source is not None:
                folder.mkdir()
                shutil.copyfile(source, original)
            if storage.digest(original) != task["source_sha256"]:
                raise ValueError("原稿摘要不符，请新建任务")

            stage = "解析结构"
            snapshot = folder / "structure.json"
            if snapshot.is_file() and storage.digest(snapshot) == task["structure_sha256"]:
                data = json.loads(snapshot.read_bytes())
            else:
                data = extract(original)
                storage.save_structure(db, folder, data)
            count = len(data["slides"])
            for index, slide in enumerate(data["slides"], 1):
                if slide["slide_number"] != index or slide["preview"] != f"previews/{index:02d}.png":
                    raise ValueError(f"第 {index} 页的预览路径与页序不符")
            stage = "渲染预览"
            digest = _preview_digest(folder / "previews", count)
            if not digest or digest != task["previews_sha256"]:
                digest = _render(folder, count)
                db.execute("UPDATE tasks SET previews_sha256=? WHERE task_id=?", (digest, folder.name))
            storage.update(db, folder.name, "parsed")
            return folder
        except Exception as exc:
            message = f"{stage}失败，{exc}"
            storage.update(db, folder.name, "failed", message)
            raise RuntimeError(f"任务 {folder.name} {message}") from exc


def main():
    parser = argparse.ArgumentParser(description="解析教学 PPTX 原生对象并渲染逐页预览")
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("source", nargs="?", type=Path, help="原始 PPTX 路径")
    inputs.add_argument("--resume", metavar="TASK_ID", help="按任务编号继续解析")
    args = parser.parse_args()
    try:
        folder = parse(args.source, resume=args.resume)
        data = json.loads((folder / "structure.json").read_bytes())
    except (ValueError, OSError, RuntimeError, sqlite3.Error) as exc:
        parser.error(str(exc))
    slides = data["slides"]
    warnings = sum(len(slide["warnings"]) for slide in slides)
    layer_warnings = sum(len(layer["warnings"]) for layer in data["layers"].values())
    print(f"任务 {folder.name} 解析完成，共 {len(slides)} 页，页面警告 {warnings} 条，"
          f"版式与母版警告 {layer_warnings} 条，结果目录 {folder}")


if __name__ == "__main__":
    main()
