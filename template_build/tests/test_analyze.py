import json
import os
import sqlite3
import unittest
from contextlib import closing
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PIL import Image
from pptx import Presentation
from pptx.util import Pt

from src.llm.deepseek_flash import DeepSeekFlash
from src.schemas import Manifest
from template_build.analyze import _model, analyze
from template_build.analyzer.agent import check_choices
from template_build.analyzer.runtime import save
from template_build.parse import parse


def read(path):
    return json.loads(path.read_bytes())


def response(n):
    return dict(slide_number=n, name="说明", style="浅色背景", page_category="内容",
                layout_type="上下", content_structure="标题和短说明", image_checks=[],
                intent_checks=[dict(intent="概念", slots=["body"], example="说明密度的含义")],
                groups=[dict(refs=["b"], reading_order=1)],
                slots=[dict(ref="a", key="title", visual_role="title", content_guidance="页面标题"),
                       dict(ref="b", key="body", visual_role="supporting", content_guidance="概念解释")],
                fixed=[], review=[], issues=[], limitations=[], trial_checks=["检查正文"])


class Replay:
    name = "offline"
    parameters = {"model": "offline"}

    def __init__(self):
        self.calls = []
        self.overrides = {}

    def __call__(self, prompt, data, images):
        if "pages" in data and "intents" in data:
            self.calls.append("intents")
            return {"pages": [dict(slide_number=p["slide_number"], intent_checks=[]) for p in data["pages"]]}
        n = data.get("slide_number")
        self.calls.append(n)
        if n in self.overrides:
            return self.overrides[n]
        if n:
            return response(n)
        pages = [p["slide_number"] for p in data["pages"]]
        return {"pages": [dict(slide_number=pages[0], decision="candidate", reason="保留首个版式")] +
                         [dict(slide_number=i, decision="duplicate", representative=pages[0],
                               reason="相同版式") for i in pages[1:]]}


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.output = root / "outputs"
        self.model = Replay()
        deck = Presentation()
        for n in range(1, 4):
            slide = deck.slides.add_slide(deck.slide_layouts[6])
            slide.notes_slide.notes_text_frame.text = "备注"
            for i in range(2):
                width = 220 if n == 3 and i else 400
                box = slide.shapes.add_textbox(Pt(40), Pt(20 + i * 90), Pt(width), Pt(60))
                box.name = f"原始对象{n}-{i}"
                frame = box.text_frame
                frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
                frame.text = f"内容{n}-{i}"
                frame.paragraphs[0].runs[0].font.size = Pt(20)
        source = root / "test.pptx"
        self.deck = deck
        deck.save(source)

        def render(path, count, **kwargs):
            previews = path.parent / "previews"
            previews.mkdir()
            for n in range(1, count + 1):
                Image.new("RGB", (1600, 900), (0, n, 0)).save(previews / f"{n:02d}.png")
            return previews

        self.render = render
        with patch("template_build.parse.render", side_effect=render):
            self.task = parse(source, output=self.output)

    def analyze(self, **options):
        return analyze(self.task.name, self.model, output=self.output, **options)

    def test_two_rounds_compatibility_and_local_correction(self):
        run = self.analyze()
        plan = read(run / "plan.json")
        self.assertTrue(plan["ready_for_trial"])
        self.assertEqual([p["decision"] for p in plan["pages"]], ["candidate", "duplicate", "candidate"])
        self.assertEqual(plan["pages"][1]["representative"], 1)
        self.assertEqual(plan["intent_coverage"], [dict(intent="概念", section_count=1,
                         required_image_count=0, rows=None, columns=None, pages=[1, 3])])
        draft = Manifest.model_validate_json((run / "manifest.draft.json").read_bytes())
        self.assertEqual([s.source_slide for s in draft.samples], [1, 3])
        self.assertEqual(draft.samples[0].slots["body"].object_name, "原始对象1-1")
        self.assertCountEqual(self.model.calls, [1, 2, 3, "intents", None])
        self.model.calls.clear()
        self.analyze(resume=run.name)
        self.assertEqual(self.model.calls, [])
        correction = response(1)
        correction["issues"] = [dict(ref="a", blocks_trial=True, problem="残留校名", action="检查模板")]
        save(run / "corrections/01.json", dict(reason="检查发现校名", analysis=correction))
        self.analyze(resume=run.name)
        self.assertEqual(self.model.calls, ["intents", None])
        self.assertEqual([p["decision"] for p in read(run / "plan.json")["pages"]],
                         ["review", "candidate", "candidate"])
        self.assertEqual(read(run / "pages/01.json")["response"], response(1))
        self.assertEqual(read(run / "run.json")["calls"], 7)
        with self.assertRaisesRegex(ValueError, "人工修正"):
            self.analyze(resume=run.name, redo=[1])
        self.assertEqual(read(run / "run.json")["status"], "completed")
        self.assertTrue((run / "manifest.draft.json").exists())

    def test_blind_review_keeps_primary_intent_and_respects_correction(self):
        original = self.model

        class AddUse(Replay):
            def __call__(self, prompt, data, images):
                result = original(prompt, data, images)
                if prompt.stem == "intents":
                    for p in result["pages"]:
                        p["intent_checks"] = [dict(intent="练习", slots=["body"], example="口答两地温差"),
                                              dict(intent="概念", slots=["body"], example="说明温差的含义"),
                                              dict(intent="数据", slots=["body"], example="缺表格")]
                return result

        self.model = AddUse()
        run = self.analyze()
        page = read(run / "pages/01.json")
        self.assertEqual(page["sample"]["suitable_for"], ["概念", "练习"])
        self.assertEqual(len(page["analysis"]["additional_intents"]), 1)
        self.assertEqual(page["response"], response(1))
        original.calls.clear()
        self.analyze(resume=run.name)
        self.assertEqual(original.calls, [])
        save(run / "corrections/01.json", dict(reason="不适合练习", analysis=response(1)))
        self.analyze(resume=run.name)
        self.assertEqual(read(run / "pages/01.json")["sample"]["suitable_for"], ["概念"])
        self.assertEqual(read(run / "pages/02.json")["sample"]["suitable_for"], ["概念", "练习"])

    def test_review_batches_use_structure_and_require_the_whole_layout(self):
        from concurrent.futures import ThreadPoolExecutor
        from template_build.analyzer.intents import review_intents

        run = self.analyze()
        records = {}
        for n in range(1, 11):
            row = read(run / "pages/01.json")
            row["sample"]["source_slide"] = n
            if n % 2:
                row["sample"]["required_image_count"] = 1
                row["sample"]["slots"]["image"] = dict(type="image", aspect_ratio=2)
                row["analysis"]["slots"].append(dict(ref="c", key="image"))
                row["refs"]["c"] = dict(position_pt=[5, 5, 200, 100])
            records[n] = row

        batches = []

        def review(prompt, data, images):
            self.assertFalse(images)
            ids = [p["slide_number"] for p in data["pages"]]
            batches.append(ids)
            return {"pages": [dict(slide_number=n, intent_checks=[
                dict(intent="练习", slots=["body"], example="依据短文口答")]) for n in ids]}

        with ThreadPoolExecutor(max_workers=1) as pool:
            changed = review_intents(records, [720, 540], run, review, pool, lambda e: None)
        self.assertEqual(batches, [[2, 4, 6, 8, 10, 1, 3, 5], [7, 9]])
        self.assertEqual(changed, {2, 4, 6, 8, 10})

    def test_all_review_or_excluded_is_complete(self):
        self.model.overrides = {n: response(n) | {"exclude_reason": "整页不可复用"} for n in (1, 2)}
        self.model.overrides[3] = response(3) | {"issues": [dict(
            ref=None, blocks_trial=True, problem="遮挡", action="检查遮挡")]}
        run = self.analyze()
        plan = read(run / "plan.json")
        self.assertTrue(plan["analysis_complete"])
        self.assertFalse(plan["ready_for_trial"])
        self.assertFalse((run / "manifest.draft.json").exists())
        self.assertEqual([p["decision"] for p in plan["pages"]], ["exclude", "exclude", "review"])

    def test_global_title_is_not_a_body_member_and_raw_response_is_kept(self):
        raw = response(1)
        raw["groups"][0]["refs"] = ["a", "b"]
        self.model.overrides[1] = raw
        run = self.analyze()
        first = read(run / "pages/01.json")
        self.assertEqual(first["response"]["groups"][0]["refs"], ["a", "b"])
        self.assertEqual(first["analysis"]["groups"][0]["refs"], ["b"])
        self.assertEqual(first["sample"]["section_count"], 1)
        self.assertEqual(self.model.calls.count(1), 1)

    def test_bad_reference_retry_and_resume(self):
        invalid = response(3)
        invalid["slots"][0]["ref"] = "missing"
        self.model.overrides[3] = invalid
        with self.assertRaisesRegex(RuntimeError, "两次调用失败"):
            self.analyze(workers=1)
        run = next((self.task / "analyses").iterdir())
        self.assertEqual(read(run / "run.json")["retries"], 1)
        self.assertEqual(read(run / "rejected/page-03-2.json")["response"], invalid)
        self.assertFalse(read(run / "plan.json")["analysis_complete"])
        with closing(sqlite3.connect(self.output / "tasks.db")) as db:
            self.assertEqual(db.execute("SELECT status FROM analyses").fetchone()[0], "failed")
            self.assertEqual(db.execute("SELECT status FROM tasks").fetchone()[0], "parsed")
        self.model = Replay()
        self.analyze(resume=run.name)
        self.assertEqual(self.model.calls, [3, "intents", None])
        self.assertTrue((run / "manifest.draft.json").exists())

    def test_invalid_comparison_and_redo_cannot_reuse_old_draft(self):
        run = self.analyze()
        self.model.overrides[None] = {"pages": [dict(slide_number=n, decision="duplicate",
                                                    representative=1, reason="无代表页") for n in (1, 2, 3)]}
        self.model.overrides[2] = response(2) | {"name": "修订版"}
        self.model.calls.clear()
        with self.assertRaisesRegex(RuntimeError, "代表页"):
            self.analyze(resume=run.name, redo=[2])
        self.assertEqual(self.model.calls, [2, None, None])
        self.assertFalse((run / "manifest.draft.json").exists())
        self.assertFalse(read(run / "plan.json")["ready_for_trial"])

    def test_redo_failure_does_not_reuse_superseded_page(self):
        run = self.analyze()
        self.model.overrides[1] = {}
        with self.assertRaisesRegex(RuntimeError, "两次调用失败"):
            self.analyze(resume=run.name, redo=[1])
        self.model = Replay()
        self.analyze(resume=run.name)
        self.assertEqual(self.model.calls, [1])
        self.assertTrue(read(run / "plan.json")["ready_for_trial"])

    def test_same_capacity_with_different_layout_cannot_be_dropped(self):
        run = self.analyze()
        records = {n: read(run / f"pages/{n:02d}.json") for n in [1, 2]}
        raw = read(run / "comparisons/1-2-3.json")["response"]
        raw["pages"] = raw["pages"][:2]
        for shift, expected in ((3, "duplicate"), (150, "candidate")):
            records[2]["refs"]["b"]["position_pt"][0] = 40 + shift
            choices = check_choices(raw, [1, 2], records, [720, 540])
            self.assertEqual(choices[2]["decision"], expected)

    def test_representative_cannot_demote_the_primary_use(self):
        run = self.analyze()
        records = {n: read(run / f"pages/{n:02d}.json") for n in [1, 2]}
        records[1]["sample"]["suitable_for"] = ["概念", "练习"]
        records[2]["sample"]["suitable_for"] = ["练习", "概念"]
        raw = read(run / "comparisons/1-2-3.json")["response"]
        raw["pages"] = raw["pages"][:2]
        choices = check_choices(raw, [1, 2], records, [720, 540])
        self.assertEqual(choices[2]["decision"], "candidate")

    def test_notes_without_run_cannot_be_filled(self):
        self.deck.slides[0].notes_slide.notes_text_frame.clear()
        path = self.output.parent / "empty-notes.pptx"
        self.deck.save(path)
        with patch("template_build.parse.render", side_effect=self.render):
            self.task = parse(path, output=self.output)
        self.assertTrue(read(self.task / "structure.json")["slides"][0]["has_notes_body"])
        first = read(self.analyze() / "plan.json")["pages"][0]
        self.assertEqual(first["decision"], "review")
        self.assertIn("备注", first["reason"])

    def test_large_group_flattens_representatives(self):
        from concurrent.futures import ThreadPoolExecutor
        from template_build.analyze import _compare

        run = self.analyze()
        records = {}
        for n in range(1, 11):
            row = read(run / "pages/01.json")
            row["analysis"]["slide_number"] = n
            records[n] = row
        with ThreadPoolExecutor(max_workers=3) as pool:
            decisions = _compare([list(records)], [720, 540], pool, records, self.task, run,
                                 self.model, lambda event: None)
        self.assertEqual(decisions[1]["decision"], "candidate")
        self.assertEqual([decisions[n].get("representative") for n in range(2, 11)], [1] * 9)

    def test_input_identity_and_corrupt_preview(self):
        run = self.analyze()
        self.model.parameters = {"model": "changed"}
        with self.assertRaisesRegex(ValueError, "新建"):
            self.analyze(resume=run.name)
        with self.assertRaisesRegex(ValueError, "不匹配"):
            self.analyze(resume="../bad")
        (self.task / "previews/02.png").write_bytes(b"bad")
        with self.assertRaisesRegex(ValueError, "预览"):
            self.analyze()
        self.assertEqual(len(self.model.calls), 5)

    @patch.dict("os.environ", {"DEEPSEEK_API_KEY": "before"})
    def test_explicit_env_only_loads_model_key_for_the_client(self):
        path = self.output.parent / ".env"
        path.write_text("UNRELATED_TEST_VAR=ignored\nexport DEEPSEEK_API_KEY = 'test-key' # note", encoding="utf-8-sig")
        self.assertEqual(_model(path).key, "test-key")
        self.assertEqual(_model(None).key, "before")
        self.assertNotIn("UNRELATED_TEST_VAR", os.environ)
        del os.environ["DEEPSEEK_API_KEY"]
        self.assertEqual(_model(path).key, "test-key")
        self.assertNotIn("DEEPSEEK_API_KEY", os.environ)
        path.write_text("DEEPSEEK_API_KEY=", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "DEEPSEEK_API_KEY"):
            _model(path)

    @patch.dict("os.environ", {"DEEPSEEK_API_KEY": "offline"})
    @patch("src.llm.deepseek_flash.urlopen")
    def test_client_sends_blind_inputs_and_retries_invalid_json(self, urlopen):
        def reply(request, timeout):
            messages = json.loads(request.data)["messages"]
            parts = messages[1]["content"]
            data = json.loads(parts[0]["text"])
            self.assertNotIn("原始对象", json.dumps(data, ensure_ascii=False))
            images = sum(p["type"] == "image_url" for p in parts)
            if "pages" in data and "intents" in data:
                self.assertEqual(images, 0)
                for field in ("object_name", "content_guidance", "suitable_for", "page_category", "intent_checks"):
                    self.assertNotIn(field, data["pages"][0])
                    self.assertNotIn(field, data["pages"][0]["slots"]["body"])
            else:
                self.assertGreaterEqual(images, 2)
            if urlopen.call_count == 1:
                body = "invalid"
            else:
                if urlopen.call_count == 2:
                    self.assertIn("retry_reason", data)
                body = json.dumps(Replay()(None, data, {}))
            return BytesIO(json.dumps({"choices": [{"finish_reason": "stop",
                                                    "message": {"content": body}}]}).encode())

        urlopen.side_effect = reply
        self.model = DeepSeekFlash()
        run = self.analyze(workers=1)
        self.assertEqual(urlopen.call_count, 6)
        self.assertEqual(read(run / "run.json")["retries"], 1)
