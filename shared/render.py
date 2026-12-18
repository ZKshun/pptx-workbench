from contextlib import closing
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from uuid import uuid4

import pypdfium2 as pdfium


def convert_to_pdf(pptx: Path, *, include_hidden: bool = False) -> bytes:
    """只向本机的 Gotenberg 服务提交一份 PPTX，直接读取 PDF 响应。"""
    boundary = uuid4().hex
    hidden = (
        f'--{boundary}\r\n'
        'Content-Disposition: form-data; name="exportHiddenSlides"\r\n\r\ntrue\r\n'
    ) if include_hidden else ""
    body = (
        f'{hidden}--{boundary}\r\n'
        'Content-Disposition: form-data; name="files"; filename="presentation.pptx"\r\n'
        'Content-Type: application/vnd.openxmlformats-officedocument.presentationml.presentation\r\n\r\n'
    ).encode() + pptx.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    try:
        with closing(HTTPConnection("127.0.0.1", 3090, timeout=120)) as client:
            client.request("POST", "/forms/libreoffice/convert", body,
                           {"Content-Type": f"multipart/form-data; boundary={boundary}"})
            response = client.getresponse()
            data = response.read()
    except (OSError, HTTPException) as exc:
        raise RuntimeError(
            "无法访问本机 LibreOffice 服务，请检查 Docker 并执行 docker compose up -d --build --wait libreoffice"
        ) from exc
    if response.status != 200:
        raise RuntimeError(f"LibreOffice 转换失败，HTTP {response.status}，{data[:500].decode('utf-8', 'replace')}")
    if not data.startswith(b"%PDF-"):
        raise RuntimeError("LibreOffice 服务未返回 PDF")
    return data


def render_pdf(document: pdfium.PdfDocument, page_count: int, previews: Path) -> Path:
    if len(document) != page_count:
        raise ValueError(f"预览页数不符，预计 {page_count} 页，实际 {len(document)} 页")
    previews.mkdir()
    for index, page in enumerate(document, 1):
        image = page.render(scale=1600 / page.get_width()).to_pil()
        image.save(previews / f"{index:02d}.png")
    return previews


def render(pptx: Path, page_count: int, *, include_hidden: bool = False) -> Path:
    with pdfium.PdfDocument(convert_to_pdf(pptx, include_hidden=include_hidden)) as document:
        return render_pdf(document, page_count, pptx.parent / "previews")
