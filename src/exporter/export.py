import argparse
import json
import shutil
import subprocess
from pathlib import Path
from uuid import uuid4

from src.exporter.adapter import build_request
from src.exporter.render import render


def write_pptx(request: dict, target: Path):
    result = subprocess.run(
        ["node", Path(__file__).with_name("automizer.js"), target.resolve()],
        input=json.dumps(request, ensure_ascii=False).encode("utf-8"),
        capture_output=True, timeout=120,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.decode("utf-8", errors="replace").strip())


def export(folder: Path) -> Path:
    """复用已有制作稿，整套生成和渲染完成后再替换上一次的成品。"""
    request = build_request(folder)
    target = folder / "presentation.pptx"
    previews = folder / "previews"
    # Windows 会保留临时目录的私有权限。让待发布文件继承运行目录的权限。
    staging = folder / (".export-" + uuid4().hex)
    staging.mkdir()
    try:
        pptx = staging / target.name
        write_pptx(request, pptx)
        images = render(pptx, len(request["pages"]))
        previous = staging / "previous"
        if previews.exists():
            previews.rename(previous)
        try:
            images.rename(previews)
            pptx.replace(target)
        except OSError:
            if previews.exists():
                previews.rename(images)
            if previous.exists():
                previous.rename(previews)
            raise
    finally:
        shutil.rmtree(staging)
    return target


def main():
    parser = argparse.ArgumentParser(description="从历史页面制作稿导出可编辑课件与 PNG 预览")
    parser.add_argument("--run-id", required=True, help="outputs 下已有的运行编号")
    args = parser.parse_args()
    folder = Path("outputs") / args.run_id
    if folder.name != args.run_id or args.run_id in {"", ".."} or not folder.is_dir():
        parser.error("请指定 outputs 下已有的运行编号")
    try:
        print(export(folder))
    except (ValueError, KeyError, OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
