import unittest
from pathlib import Path

from src.agents.page_designer.agent import design
from src.agents.page_producer.agent import merge_notes, produce
from src.schemas import Design, Lesson, Manifest
from src.tools.templates import candidates, validate_inputs


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.root = Path("benchmarks/themes/academic")
        self.course = Path("benchmarks/lessons/physics")
        self.lesson = Lesson.model_validate_json((self.course / "content.json").read_bytes())
        self.theme = Manifest.model_validate_json((self.root / "manifest.json").read_bytes())
        self.page = self.lesson.pages[12]
        self.choice = Design(page_id="p13", sample_id="comparison-images",
                             selection_reason="双图对照", presentation_strategy="位置与温度平行分行")

    def test_missing_asset(self):
        self.page.asset_ids[0] = "missing"
        with self.assertRaisesRegex(ValueError, "p13 素材"):
            validate_inputs(self.lesson, self.theme, self.course, self.root)

    def test_wrong_table_size(self):
        page = self.lesson.pages[9]
        page.table.append(["5", "98", "持续翻滚"])
        with self.assertRaisesRegex(ValueError, "p10 没有匹配"):
            candidates(page, self.theme)

    def test_design_order_and_candidate(self):
        self.lesson.pages = [self.page]
        for pages, error in [([], "缺页"), ([dict(self.choice.model_dump(), sample_id="cover-photo")], "候选")]:
            with self.assertRaisesRegex(ValueError, error):
                design(self.lesson, self.theme, self.root, lambda *_: {"pages": pages})

    def test_production_constraints(self):
        sample, = candidates(self.page, self.theme)
        self.assertEqual(sample.sample_id, "comparison-images")
        text = {"left_title": "蒸发", "left_body": "只发生在液体表面",
                "right_title": "沸腾", "right_body": "达到沸点并持续吸热"}
        draft = {"bindings": text, "assets": {"left_image": "linen", "right_image": "boil"},
                 "speaker_notes": "", "overrides": {}}
        for change, error in [
            ({"bindings": dict(text, extra="多余")}, "文字槽位"),
            ({"bindings": dict(text, right_body="达到沸点")}, "吸热"),
            ({"bindings": dict(text, left_body="表面\n" * 10)}, "容量"),
            ({"assets": {"left_image": "boil", "right_image": "linen"}}, "素材"),
            ({"overrides": {"right_body": "错误"}}, "强调内容"),
        ]:
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                produce(self.lesson, self.page, self.choice, self.theme, sample, lambda *_: draft | change)

    def test_duplicate_notes(self):
        original = self.page.speaker_notes
        for extra in ("", original, original.replace("，两者", "：两者"), "两者都吸热。"):
            self.assertEqual(merge_notes(original, extra), original)
        self.assertEqual(merge_notes(original, "追问海拔的影响。"), original + "\n追问海拔的影响。")
        self.assertEqual(merge_notes(original, original + "补充。"), original + "\n补充。")

    def test_table_caption_and_values(self):
        page = self.lesson.pages[9]
        sample, = candidates(page, self.theme)
        choice = self.choice.model_copy(update={"page_id": page.page_id, "sample_id": sample.sample_id})
        draft = {"bindings": {"label": "读表提示", "body": "水温约为 98 ℃"},
                 "assets": {}, "speaker_notes": "", "overrides": {}}
        result = produce(self.lesson, page, choice, self.theme, sample, lambda *_: draft)
        self.assertEqual(result.bindings["label"], "课堂模拟记录")
        self.assertEqual(result.bindings["table"], page.table)
