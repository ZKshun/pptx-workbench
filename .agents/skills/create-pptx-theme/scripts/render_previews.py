import argparse
import json
import sys
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
from src.exporter.render import convert_to_pdf


def render(theme: Path):
    """从原生样板按放映顺序生成预览和带编号的审阅图。"""
    manifest = json.loads((theme / "manifest.json").read_bytes())
    samples = manifest["samples"]
    source = (theme / manifest["template_file"]).resolve()
    previews = theme / "previews"
    if source.parent != theme.resolve() or source.suffix.lower() != ".pptx":
        raise ValueError("模板应为当前主题目录中的 PPTX 文件")
    for index, sample in enumerate(samples, 1):
        target = (theme / sample["preview"]).resolve()
        if (sample["source_slide"] != index or target.parent != previews.resolve()
                or target.name != sample["sample_id"] + ".png"):
            raise ValueError(f"请检查第 {index} 页的页码和预览路径")
    work = Path(".work")
    work.mkdir(exist_ok=True)
    with pdfium.PdfDocument(convert_to_pdf(source)) as pdf:
        if len(pdf) != len(samples):
            raise ValueError(f"渲染出 {len(pdf)} 页，清单有 {len(samples)} 页")
        previews.mkdir(exist_ok=True)
        sheet = Image.new("RGB", (3 * 368, ((len(pdf) + 2) // 3) * 232), "#e9edf1")
        draw = ImageDraw.Draw(sheet)
        for index, sample in enumerate(samples):
            page = pdf[index]
            image = page.render(scale=960 / page.get_width()).to_pil()
            image.save(theme / sample["preview"])
            image.thumbnail((360, 203))
            x, y = index % 3 * 368 + 4, index // 3 * 232 + 4
            sheet.paste(image, (x, y))
            draw.text((x, y + 207), f"{index+1:02}  {sample['sample_id']}", fill="#203040")
        overview = work / f"{theme.name}-overview.jpg"
        sheet.save(overview, quality=92)
        print(f"共 {len(samples)} 页，审阅图位于 {overview}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="渲染 PPTX Workbench 主题包的真实预览")
    parser.add_argument("theme", type=Path)
    args = parser.parse_args()
    try:
        render(args.theme)
    except (OSError, RuntimeError, ValueError) as exc:
        parser.error(str(exc))
