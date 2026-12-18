import json
import sqlite3
import unittest
from contextlib import closing
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pypdfium2 as pdf
from PIL import Image
from pptx import Presentation
from pptx.util import Pt

from shared import exporter
from template_build.analyze import analyze
from template_build.analyzer.runtime import save
from template_build.parse import parse
from template_build.tests.test_analyze import Replay
from template_build.trial import trial
from template_build.trial_visual import inspect_page
from src.schemas import Sample


def read(path):
    return json.loads(path.read_bytes())


def blank_pdf(count):
    stream = BytesIO()
    with pdf.PdfDocument.new() as document:
        for _ in range(count):
            document.new_page(width=720, height=540).close()
        document.save(stream)
    return stream.getvalue()


class TrialTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        source = root / "示例.pptx"
        self.output = root / "outputs"
        deck = Presentation()
        for n in range(2):
            slide = deck.slides.add_slide(deck.slide_layouts[6])
            slide.notes_slide.notes_text_frame.text = "旧备注"
            for j in range(2):
                box = slide.shapes.add_textbox(Pt(30), Pt(20 + j * 90), Pt(450 - 100 * n), Pt(70))
                box.name = f"原生对象 {j}"
                frame = box.text_frame
                frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
                frame.text = f"旧稿 {n} {j}"
                frame.paragraphs[0].runs[0].font.size = Pt(20)
        deck.save(source)

        def previews(path, count, **options):
            folder = path.parent / "previews"
            folder.mkdir()
            for n in range(count):
                Image.new("RGB", (1600, 1200), (n, 0, 1)).save(folder / f"{n + 1:02d}.png")
            return folder

        with patch("template_build.parse.render", side_effect=previews):
            self.task = parse(source, output=self.output)
        self.analysis = analyze(self.task.name, Replay(), output=self.output)
        self.plan = read(self.analysis / "plan.json")
        self.assertEqual([p["decision"] for p in self.plan["pages"]], ["candidate", "candidate"])

    def run_trial(self, **kwargs):
        return trial(self.task.name, self.analysis.name, output=self.output, **kwargs)

    def test_partial_resume_and_preserve_completed_result(self):
        with patch("template_build.trial.render.convert_to_pdf", side_effect=RuntimeError("离线")):
            with self.assertRaisesRegex(RuntimeError, "离线"):
                self.run_trial(samples=["s001"])
        failed = next((self.analysis / "trials").iterdir())
        with closing(sqlite3.connect(self.output / "tasks.db")) as db:
            self.assertEqual(db.execute("SELECT status FROM trials").fetchone()[0], "failed")
        self.assertFalse((failed / "report.json").exists())
        cases = read(failed / "cases.json")
        save(failed / "cases.json", cases[::-1])
        with self.assertRaisesRegex(ValueError, "变化"):
            self.run_trial(resume=failed.name)
        save(failed / "cases.json", cases)
        self.assertTrue((failed / "trial.pptx").is_file())
        with patch.object(exporter, "write_pptx", side_effect=AssertionError("重复写入")), \
                patch("template_build.trial.render.convert_to_pdf", return_value=blank_pdf(2)) as convert:
            run = self.run_trial(resume=failed.name)
            self.assertEqual(self.run_trial(resume=failed.name), run)
            self.assertEqual(convert.call_count, 1)
        report = read(run / "report.json")
        self.assertTrue(report["partial"])
        self.assertEqual(report["page_count"], 2)
        self.assertEqual(report["counts"]["blocked"], 1)
        row = report["samples"][0]
        self.assertTrue((run / row["source_preview"]).exists())
        self.assertEqual(row["trial_checks"], read(self.analysis / "pages/01.json")["analysis"]["trial_checks"])
        self.assertEqual([c["output_slide"] for c in row["cases"]], [1, 2])
        for case in row["cases"]:
            self.assertIn("blank_page", [i["code"] for i in case["issues"]])
            self.assertTrue((run / case["preview"]).is_file())
        with self.assertRaisesRegex(ValueError, "变化"):
            self.run_trial(resume=run.name, samples=["s002"])
        with patch("template_build.trial.render.convert_to_pdf", side_effect=RuntimeError("服务失败")):
            with self.assertRaisesRegex(RuntimeError, "服务失败"):
                self.run_trial()
        self.assertEqual(read(run / "report.json"), report)
        self.assertEqual(read(run / "run.json")["status"], "completed")
        (run / "previews/02.png").write_bytes(b"broken")
        with self.assertRaisesRegex(ValueError, "产物"):
            self.run_trial(resume=run.name)

    def test_mismatched_draft_and_candidate_selection(self):
        with self.assertRaisesRegex(ValueError, "候选清单"):
            self.run_trial(samples=["s999"])
        with self.assertRaisesRegex(ValueError, "不匹配"):
            self.run_trial(resume="../bad")
        path = self.analysis / "manifest.draft.json"
        data = read(path)
        slots = data["samples"][0]["slots"]
        data["samples"][0]["slots"] = dict(reversed(list(slots.items())))
        save(path, data)
        with self.assertRaisesRegex(ValueError, "分析记录"):
            self.run_trial()
        data["samples"][0]["slots"] = slots
        slots["body"]["object_name"] = "错位"
        save(path, data)
        with self.assertRaisesRegex(ValueError, "分析记录"):
            self.run_trial()
        self.assertFalse((self.analysis / "trials").exists())

    def test_incomplete_and_changed_snapshot(self):
        save(self.analysis / "plan.json", self.plan | {"analysis_complete": False})
        with self.assertRaisesRegex(ValueError, "快照"):
            self.run_trial()
        save(self.analysis / "plan.json", self.plan)
        (self.task / "source.pptx").write_bytes(b"other")
        with self.assertRaisesRegex(ValueError, "原稿"):
            self.run_trial()

    def test_visual_missing_character_and_page_bounds(self):
        sample = Sample.model_validate(read(self.analysis / "pages/01.json")["sample"])
        data = read(self.task / "structure.json")
        case = dict(lesson_id="demo", case_id="s001-normal", kind="normal",
                    bindings={"title": "甲", "body": "乙"})
        with patch("template_build.trial.trial_visual._glyphs",
                   return_value=[("甲", 60, 30, 80, 45), ("乙", 715, 210, 725, 225)]):
            result = inspect_page(None, self.task / "previews/01.png", data["slides"][0],
                                  data["size_pt"], sample, case, [])
        self.assertIn("page_bounds", [i["code"] for i in result["issues"]])
        self.assertEqual(result["slots"]["body"]["missing_chars"], 1)
        self.assertEqual(result["slots"]["title"]["missing_chars"], 0)

    def test_overlapping_glyphs_and_weak_limit_are_not_a_pass(self):
        sample = Sample.model_validate(read(self.analysis / "pages/01.json")["sample"])
        data = read(self.task / "structure.json")
        slide = data["slides"][0]
        for shape in slide["elements"]:
            shape["position_pt"] = [30, 20, 450, 70]
        case = dict(lesson_id="demo", case_id="s001-limit", kind="limit",
                    bindings={"title": "甲", "body": "甲"}, untested=["body"],
                    measures={"body": {"fill_ratio": 0.45}})
        with patch("template_build.trial_visual._glyphs", return_value=[("甲", 50, 30, 65, 45)]):
            result = inspect_page(None, self.task / "previews/01.png", slide, data["size_pt"], sample, case, [])
        self.assertEqual({i["code"] for i in result["issues"] if i["status"] == "review"},
                         {"ambiguous_text", "low_coverage"})
