import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PIL import Image

from src.exporter.render import render


def convert(args, **kwargs):
    pdf = Path(args[args.index("--outdir") + 1]) / Path(args[-1]).with_suffix(".pdf").name
    first, second = (Image.new("RGB", (160, 90), color) for color in ("red", "blue"))
    first.save(pdf, save_all=True, append_images=[second])
    return subprocess.CompletedProcess(args, 0)


@patch("src.exporter.render.shutil.which", return_value=sys.executable)
@patch("src.exporter.render.subprocess.run", side_effect=convert)
class RenderTests(unittest.TestCase):
    def test_numbered_previews_in_page_order(self, process, _):
        with TemporaryDirectory() as tmp:
            previews = render(Path(tmp) / "课堂 示例.pptx", 2)
            self.assertEqual(list(Path(tmp).iterdir()), [previews])
            self.assertEqual(sorted(p.name for p in previews.iterdir()), ["01.png", "02.png"])
            for name, channel in (("01.png", 0), ("02.png", 2)):
                with Image.open(previews / name) as image:
                    self.assertEqual(image.format, "PNG")
                    self.assertEqual(image.size, (1600, 900))
                    self.assertGreater(image.getpixel((0, 0))[channel], 240)

    def test_no_pdf_despite_zero_exit_code(self, process, _):
        process.side_effect = None
        process.return_value = subprocess.CompletedProcess([], 0, stderr="无法加载源文件")
        with TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(RuntimeError, "无法加载源文件"):
                render(Path(tmp) / "missing.pptx", 1)
            self.assertFalse(list(Path(tmp).iterdir()))

    def test_page_count_mismatch_leaves_no_previews(self, process, _):
        with TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, "页数"):
                render(Path(tmp) / "presentation.pptx", 3)
            self.assertFalse(list(Path(tmp).iterdir()))
