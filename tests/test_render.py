import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PIL import Image

from shared.render import render


def two_pages():
    pdf = BytesIO()
    first, second = (Image.new("RGB", (160, 90), color) for color in ("red", "blue"))
    first.save(pdf, format="PDF", save_all=True, append_images=[second])
    return pdf.getvalue()


class RenderTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pptx = Path(tmp.name) / "课堂 示例.pptx"
        self.pptx.write_bytes(b"PK\x03\x04\x00\xff")
        self.connect = self.enterContext(patch("shared.render.HTTPConnection"))
        self.client = self.connect.return_value
        self.response = self.client.getresponse.return_value
        self.response.status = 200
        self.response.read.return_value = two_pages()

    def test_upload_pptx_and_render_in_page_order(self):
        previews = render(self.pptx, 2)
        self.connect.assert_called_once_with("127.0.0.1", 3090, timeout=120)
        method, path, body, headers = self.client.request.call_args.args
        self.assertEqual((method, path), ("POST", "/forms/libreoffice/convert"))
        boundary = headers["Content-Type"].split("boundary=")[1].encode()
        self.assertIn(b'name="files"; filename="presentation.pptx"', body)
        self.assertNotIn(b'exportHiddenSlides', body)
        self.assertTrue(body.endswith(b"\r\n\r\n" + self.pptx.read_bytes() + b"\r\n--" + boundary + b"--\r\n"))
        self.client.close.assert_called_once()
        self.assertEqual(set(self.pptx.parent.iterdir()), {self.pptx, previews})
        self.assertEqual(sorted(p.name for p in previews.iterdir()), ["01.png", "02.png"])
        for name, channel in (("01.png", 0), ("02.png", 2)):
            with Image.open(previews / name) as image:
                self.assertEqual(image.format, "PNG")
                self.assertEqual(image.size, (1600, 900))
                self.assertGreater(image.getpixel((0, 0))[channel], 240)

    def test_include_hidden_slides(self):
        render(self.pptx, 2, include_hidden=True)
        _, _, body, headers = self.client.request.call_args.args
        boundary = headers["Content-Type"].split("boundary=")[1].encode()
        field = b'Content-Disposition: form-data; name="exportHiddenSlides"\r\n\r\ntrue\r\n'
        self.assertTrue(body.startswith(b"--" + boundary + b"\r\n" + field + b"--" + boundary + b"\r\n"))

    def test_service_unavailable(self):
        self.client.request.side_effect = ConnectionRefusedError()
        with self.assertRaisesRegex(RuntimeError, "docker compose up"):
            render(self.pptx, 2)
        self.client.close.assert_called_once()

    def test_bad_response_or_page_count_leaves_no_previews(self):
        for status, data, error, message in [
            (503, b"busy", RuntimeError, "503.*busy"),
            (200, b"not a PDF", RuntimeError, "未返回 PDF"),
            (200, two_pages(), ValueError, "页数"),
        ]:
            with self.subTest(message=message):
                self.response.status = status
                self.response.read.return_value = data
                with self.assertRaisesRegex(error, message):
                    render(self.pptx, 1)
                self.assertFalse((self.pptx.parent / "previews").exists())
