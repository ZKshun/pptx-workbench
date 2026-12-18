import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from src.schemas import Manifest
from template_build.analyzer.agent import check_page
from template_build.analyzer.manifest import build_sample
from template_build.analyzer.runtime import request
from template_build.extract import extract
from template_build.tests.test_analysis_benchmarks import reference_page


class PlannedSampleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = Path("benchmarks/themes/academic")
        cls.slides = extract(folder / "template.pptx")["slides"]
        cls.samples = Manifest.model_validate_json((folder / "manifest.json").read_bytes()).samples

    def page(self, number=20):
        slide = deepcopy(self.slides[number - 1])
        analysis, refs = reference_page(slide, self.samples[number - 1])
        return slide, analysis, refs

    def test_capacity_and_native_binding(self):
        slide, analysis, refs = self.page(16)
        obj = refs["d"]
        obj["name"] = "文本框 153"
        obj["margins_pt"].update(lIns=20, rIns=20, tIns=15, bIns=15)
        sample, issues = build_sample(slide, analysis, refs)
        self.assertEqual(issues, [])
        self.assertEqual((sample["sample_id"], sample["section_count"]), ("s016", 3))
        slot = sample["slots"]["item1_body"]
        self.assertEqual(slot["object_name"], "文本框 153")
        self.assertEqual((slot["font_size"], slot["line_chars"], slot["max_lines"]), (19, 22, 1))

    def test_invalid_model_output_requires_retry(self):
        for change in [
            lambda a: a["fixed"].clear(),
            lambda a: a["review"].append({"ref": "d", "reason": "复核"}),
            lambda a: a["fixed"][0].update(supports=["b"]),
            lambda a: a["issues"].append({"ref": "unknown", "blocks_trial": False}),
            lambda a: a["groups"][0]["refs"].append("a"),
            lambda a: a["groups"][0]["refs"].append("b"),
            lambda a: a["slots"][1].update(key="subtitle"),
            lambda a: a["slots"][1].update(key="title"),
            lambda a: a["slots"][1].update(visual_role="data"),
        ]:
            slide, analysis, refs = self.page()
            change(analysis)
            with self.subTest(analysis=analysis), self.assertRaises(ValueError):
                build_sample(slide, analysis, refs)

    def test_group_and_asset_order(self):
        for change in [
            lambda a: a["groups"].reverse(),
            lambda a: a["slots"].reverse(),
            lambda a: a["slots"][1].update(key="right_image"),
        ]:
            slide, analysis, refs = self.page(13)
            change(analysis)
            with self.subTest(analysis=analysis), self.assertRaises(ValueError):
                build_sample(slide, analysis, refs)

    def test_reversed_left_right_references(self):
        slide, analysis, refs = self.page(13)
        left, right = [s for s in analysis["slots"] if s["key"].endswith("image")]
        for group in analysis["groups"]:
            swap = {left["ref"]: right["ref"], right["ref"]: left["ref"]}
            group["refs"] = [swap.get(ref, ref) for ref in group["refs"]]
        left["ref"], right["ref"] = right["ref"], left["ref"]
        with self.assertRaisesRegex(ValueError, "左右"):
            build_sample(slide, analysis, refs)

    def test_review_exclusion_and_title_only(self):
        slide, analysis, refs = self.page()
        analysis["exclude_reason"] = "仅供原课件使用"
        self.assertIsNone(build_sample(slide, analysis, refs)[0])
        analysis["exclude_reason"] = ""
        analysis["review"], analysis["fixed"] = analysis["fixed"], []
        self.assertIsNone(build_sample(slide, analysis, refs)[0])
        analysis["fixed"], analysis["review"] = analysis["review"], []
        analysis["groups"].clear()
        for slot in analysis["slots"][1:]:
            analysis["fixed"].append({"ref": slot["ref"], "reason": "误判"})
        analysis["slots"] = analysis["slots"][:1]
        analysis["intent_checks"] = []
        sample, issues = build_sample(slide, analysis, refs)
        self.assertIsNone(sample)
        self.assertTrue(issues[0]["blocks_trial"])

    def test_native_risks_override_model(self):
        for problem in [
            {"name": "title"}, {"group_path": [9]}, {"type": "formula"},
            {"margins_pt": {}}, {"font_size": None}, {"position_pt": [0, 0, 100, 2]},
        ]:
            slide, analysis, refs = self.page()
            refs["d"].update(problem)
            sample, issues = build_sample(slide, analysis, refs)
            with self.subTest(problem=problem):
                self.assertIsNone(sample)
                self.assertTrue(any(i["ref"] == "d" and i["blocks_trial"] for i in issues))

    def test_page_and_object_risks_are_preserved_together(self):
        slide, analysis, refs = self.page()
        slide.update(has_notes_body=False, has_animation=True)
        refs["b"].update(type="text", placeholder={}, text="")
        sample, issues = build_sample(slide, analysis, refs)
        self.assertIsNone(sample)
        self.assertEqual({i["problem"] for i in issues}, {"缺少讲者备注正文框", "包含动画时间轴", "页内空文字占位符"})

    def test_fixed_formula_table_and_merged_cells(self):
        slide, analysis, refs = self.page(19)
        table = next(s for s in analysis["slots"] if s["key"] == "table")
        ref = table["ref"]
        cell = refs[ref]["cells"][0][0]
        cell["merge"] = {"gridSpan": "2"}
        self.assertIsNone(build_sample(slide, analysis, refs)[0])
        cell["merge"].clear()
        cell["paragraphs"][0]["runs"].append({"text": "[公式]", "math_tokens": ["x"]})
        for fixed in (False, True):
            if fixed:
                analysis["slots"].remove(table)
                analysis["intent_checks"] = []
                analysis["groups"][0]["refs"].remove(ref)
                analysis["fixed"].append({"ref": ref, "reason": "误判为装饰"})
            sample, issues = build_sample(slide, analysis, refs)
            self.assertIsNone(sample)
            self.assertEqual(issues[0]["ref"], ref)

    def test_swapped_group_titles_and_empty_notes(self):
        slide, analysis, refs = self.page(16)
        a, b = analysis["slots"][1], analysis["slots"][5]
        a["ref"], b["ref"] = b["ref"], a["ref"]
        with self.assertRaisesRegex(ValueError, "标题"):
            build_sample(slide, analysis, refs)
        slide, analysis, refs = self.page(16)
        slide["notes_ready"] = False
        sample, issues = build_sample(slide, analysis, refs)
        self.assertIsNone(sample)
        self.assertIn("备注", issues[0]["problem"])

    def test_table_does_not_add_a_section_and_unknown_refs_still_fail(self):
        slide, answer, refs = self.page(19)
        answer["groups"] = [dict(refs=["b"], reading_order=1), dict(refs=["c", "d"], reading_order=2)]
        page = check_page(answer, slide, refs, 24)
        self.assertEqual(page["sample"]["section_count"], 1)
        self.assertIn("table", page["sample"]["slots"])
        self.assertEqual(len(answer["groups"]), 2)
        self.assertEqual(page["analysis"]["groups"][0]["reading_order"], 1)
        answer["groups"][0]["refs"] = ["missing"]
        with self.assertRaises(ValueError):
            check_page(answer, slide, refs, 24)

    def test_single_body_declares_one_group_even_on_cover(self):
        slide, answer, refs = self.page(1)
        answer["groups"] = []
        page = check_page(answer, slide, refs, 24)
        self.assertEqual(page["sample"]["section_count"], 1)
        self.assertEqual(answer["groups"], [])

    def test_two_ordered_items_match_v1_slot_keys(self):
        slide, answer, refs = self.page(14)
        for slot in answer["slots"]:
            slot["key"] = slot["key"].replace("left_", "item1_").replace("right_", "item2_")
        page = check_page(answer, slide, refs, 24)
        slots = page["sample"]["slots"]
        self.assertEqual(slots["right_body"]["object_name"], "right_body")
        self.assertEqual(slots["left_title"]["object_name"], "left_title")
        self.assertEqual(answer["slots"][-1]["key"], "item2_body")

    def test_evidence_projects_only_valid_unique_intents(self):
        slide, answer, refs = self.page(19)
        answer["intent_checks"] = [
            dict(intent="概念", slots=["title"], example="孤立标题"),
            dict(intent="数据", slots=["body"], example="仅有一段话"),
            dict(intent="对比", slots=["body", "table"], example="比较温度"),
            dict(intent="数据", slots=["body", "table"], example="读取温度"),
            dict(intent="对比", slots=["body", "table"], example="比较降雨量")]
        page = check_page(answer, slide, refs, 24)
        self.assertEqual(page["sample"]["suitable_for"], ["对比", "数据"])
        self.assertNotIn("intent_checks", page["sample"])
        self.assertNotIn("image_checks", page["sample"])
        answer["intent_checks"] = answer["intent_checks"][:2]
        result = check_page(answer, slide, refs, 24)
        self.assertIsNone(result["sample"])
        self.assertIn("教学用途", result["analysis"]["issues"][0]["problem"])
        answer["intent_checks"][0]["slots"] = ["unknown"]
        slide["has_notes_body"] = False
        with self.assertRaisesRegex(ValueError, "依据"):
            check_page(answer, slide, refs, 24)

    def test_picture_must_be_checked_and_assigned_separately(self):
        slide, answer, refs = self.page(2)
        key = answer["image_checks"][0]["ref"]
        with self.assertRaisesRegex(ValueError, "image_checks"):
            check_page(answer | dict(image_checks=[]), slide, refs, 24)
        answer["slots"] = [s for s in answer["slots"] if s["ref"] != key]
        with self.assertRaisesRegex(ValueError, "遗漏.*image"):
            check_page(answer, slide, refs, 24)
        answer["fixed"].append(dict(ref=key, reason="误判为固定"))
        result = check_page(answer, slide, refs, 24)
        self.assertIsNone(result["sample"])
        self.assertEqual(result["analysis"]["issues"][0]["source"], "image_check")

    def test_image_uncertainty_is_retried_once_then_reviewed(self):
        for reason in ("contradiction", "uncertain", "name"):
            slide, answer, refs = self.page(2)
            item = answer["image_checks"][0]
            if reason == "name":
                refs[item["ref"]]["name"] = ""
            else:
                item["keep_on_topic_change"] = True if reason == "contradiction" else None
            model = Mock(return_value=answer)
            path = Path(self.enterContext(TemporaryDirectory())) / "pages/02.json"
            events = []
            args = (model, "page", path, {}, {}, lambda raw: check_page(raw, slide, refs, 24), events.append)
            result = request(*args)
            self.assertIsNone(result["sample"])
            self.assertIn("retry_reason", model.call_args.args[1])
            self.assertTrue(result["analysis"]["issues"][0]["blocks_trial"])
            self.assertEqual(request(*args), result)
            self.assertEqual(model.call_count, 2)
