import json
import sqlite3
import unittest
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PIL import Image
from pptx import Presentation

from template_build.parse import parse


class TaskTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.output = Path(tmp.name) / "outputs"
        self.source = Path(tmp.name) / "课堂 示例.pptx"
        deck = Presentation()
        deck.slides.add_slide(deck.slide_layouts[6])
        deck.save(self.source)
        self.render = self.enterContext(patch("template_build.parse.render", side_effect=self.make_preview))

    def make_preview(self, source, count, *, include_hidden):
        self.assertTrue(include_hidden)
        self.assertEqual(count, 1)
        self.assertEqual(source.read_bytes(), self.source.read_bytes())
        previews = source.parent / "previews"
        previews.mkdir()
        Image.new("RGB", (1600, 1200)).save(previews / "01.png")
        return previews

    def task(self):
        with closing(sqlite3.connect(self.output / "tasks.db")) as db:
            db.row_factory = sqlite3.Row
            return db.execute("SELECT * FROM tasks").fetchone()

    def test_save_and_resume_without_repeating_work(self):
        original = self.source.read_bytes()
        folder = parse(self.source, output=self.output)
        row = self.task()
        self.assertEqual(row["status"], "parsed")
        self.assertEqual(row["source_sha256"], sha256(original).hexdigest())
        self.assertEqual(row["task_id"], folder.name)
        self.assertEqual(self.source.read_bytes(), original)
        self.assertEqual((folder / "source.pptx").read_bytes(), original)
        data = json.loads((folder / "structure.json").read_bytes())
        self.assertTrue((folder / data["slides"][0]["preview"]).is_file())
        self.source.unlink()
        with patch("template_build.parse.extract") as extract:
            self.assertEqual(parse(resume=folder.name, output=self.output), folder)
            extract.assert_not_called()
        self.render.assert_called_once()

    def test_render_failure_preserves_structure_for_retry(self):
        self.render.side_effect = RuntimeError("渲染服务不可用")
        with self.assertRaisesRegex(RuntimeError, "渲染服务不可用") as failure:
            parse(self.source, output=self.output)
        row = self.task()
        self.assertIn(row["task_id"], str(failure.exception))
        self.assertEqual(row["status"], "failed")
        self.assertIn("渲染服务不可用", row["error"])
        folder = self.output / row["task_id"]
        self.assertTrue((folder / "structure.json").is_file())
        self.assertFalse((folder / "previews").exists())
        self.render.side_effect = self.make_preview
        with patch("template_build.parse.extract") as extract:
            parse(resume=folder.name, output=self.output)
            extract.assert_not_called()
        self.assertEqual(self.task()["status"], "parsed")
        self.assertIsNone(self.task()["error"])

    def test_reject_invalid_preview_and_repair_missing_files(self):
        def broken(source, count, **options):
            previews = self.make_preview(source, count, **options)
            (previews / "01.png").write_bytes(b"not PNG")
            return previews

        self.render.side_effect = broken
        with self.assertRaisesRegex(RuntimeError, "预览"):
            parse(self.source, output=self.output)
        folder = self.output / self.task()["task_id"]
        self.assertFalse((folder / "previews").exists())
        self.render.side_effect = self.make_preview
        parse(resume=folder.name, output=self.output)
        image = folder / "previews/01.png"
        image.unlink()
        (folder / "structure.json").write_text("{}", encoding="utf-8")
        parse(resume=folder.name, output=self.output)
        self.assertTrue(image.is_file())
        self.assertEqual(len(json.loads((folder / "structure.json").read_bytes())["slides"]), 1)

    def test_resume_detects_swapped_pages(self):
        deck = Presentation(self.source)
        deck.slides.add_slide(deck.slide_layouts[6])
        deck.save(self.source)

        def two_pages(source, count, **options):
            previews = source.parent / "previews"
            previews.mkdir()
            for index, color in enumerate(("red", "blue"), 1):
                Image.new("RGB", (1600, 1200), color).save(previews / f"{index:02d}.png")
            return previews

        self.render.side_effect = two_pages
        folder = parse(self.source, output=self.output)
        first, second = folder / "previews/01.png", folder / "previews/02.png"
        red, blue = first.read_bytes(), second.read_bytes()
        first.write_bytes(blue)
        second.write_bytes(red)
        parse(resume=folder.name, output=self.output)
        self.assertEqual((first.read_bytes(), second.read_bytes()), (red, blue))

    def test_corrupt_file_never_reaches_renderer(self):
        self.source.write_bytes(b"not a PPTX")
        with self.assertRaisesRegex(RuntimeError, "解析结构失败"):
            parse(self.source, output=self.output)
        self.assertEqual(self.task()["status"], "failed")
        self.render.assert_not_called()

    def test_reject_unknown_task_and_changed_source_or_version(self):
        folder = parse(self.source, output=self.output)
        for task_id in ("../" + folder.name, "0" * 32):
            with self.assertRaises(ValueError):
                parse(resume=task_id, output=self.output)
        with patch("template_build.storage.PARSER_VERSION", "other"), self.assertRaisesRegex(ValueError, "版本"):
            parse(resume=folder.name, output=self.output)
        (folder / "source.pptx").write_bytes(b"changed")
        with self.assertRaisesRegex(RuntimeError, "原稿"):
            parse(resume=folder.name, output=self.output)
        self.render.assert_called_once()
