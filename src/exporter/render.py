import os
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import pypdfium2 as pdfium


def render(pptx: Path, page_count: int) -> Path:
    """用独立的 LibreOffice 配置转出临时 PDF，在待发布目录生成逐页预览。"""
    soffice = shutil.which("soffice")
    if not soffice and os.name == "nt":
        soffice = Path(os.environ["ProgramFiles"]) / "LibreOffice/program/soffice.com"
    if not soffice or not Path(soffice).is_file():
        raise FileNotFoundError("未找到 LibreOffice，请安装并将 soffice 加入 PATH")

    with TemporaryDirectory(dir=pptx.parent.resolve()) as tmp:
        root = Path(tmp)
        pdf = root / pptx.with_suffix(".pdf").name
        result = subprocess.run([
            soffice, f"-env:UserInstallation={(root / 'profile').as_uri()}",
            "--headless", "--convert-to", "pdf", "--outdir", root, pptx.resolve(),
        ], capture_output=True, encoding="utf-8", errors="replace", timeout=120)
        if result.returncode or not pdf.is_file():
            raise RuntimeError(f"LibreOffice 转换失败，{result.stderr or result.stdout}")

        previews = pptx.parent / "previews"
        with pdfium.PdfDocument(pdf) as document:
            if len(document) != page_count:
                raise ValueError(f"预览页数不符，预计 {page_count} 页，实际 {len(document)} 页")
            previews.mkdir()
            for index, page in enumerate(document, 1):
                image = page.render(scale=1600 / page.get_width()).to_pil()
                image.save(previews / f"{index:02d}.png")
        return previews
