import base64
import json
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from src.agents.page_designer.agent import design
from src.agents.page_producer.agent import merge_notes, produce
from src.llm.deepseek_flash import DeepSeekFlash
from src.schemas import Design, Lesson, Manifest
from src.tools.templates import candidates, image_fit, validate_inputs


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
            candidates(page, self.theme, self.lesson.assets)

    def test_diagram_uses_full_image_and_avoids_banner(self):
        lesson = Lesson.model_validate_json(Path("benchmarks/lessons/mathematics/content.json").read_bytes())
        page = lesson.pages[13]
        choices = candidates(page, self.theme, lesson.assets)
        self.assertEqual([s.sample_id for s in choices], ["photo-left", "photo-right", "measurement"])
        wide = next(s for s in self.theme.samples if s.sample_id == "photo-wide")
        fit = image_fit(page, wide, lesson.assets)["image"]
        self.assertAlmostEqual(fit["slot_usage"], 0.318, places=3)
        self.assertEqual(fit["display_width_pt"], fit["display_height_pt"])
        self.assertNotIn("crop_fraction", fit)
        lesson.assets["meet"].width = 2800
        self.assertEqual(candidates(page, self.theme, lesson.assets)[0].sample_id, "photo-wide")

    def test_photo_crop_and_pair_order(self):
        lesson = Lesson.model_validate_json(Path("benchmarks/lessons/biology/content.json").read_bytes())
        page = lesson.pages[19]
        choices = candidates(page, self.theme, lesson.assets)
        self.assertEqual(choices[0].sample_id, "photo-left")
        wide = next(s for s in self.theme.samples if s.sample_id == "photo-wide")
        self.assertAlmostEqual(image_fit(page, wide, lesson.assets)["image"]["crop_fraction"], 0.682, places=3)
        pair, = candidates(self.page, self.theme, self.lesson.assets)
        fit = image_fit(self.page, pair, self.lesson.assets)
        self.assertEqual([fit[k]["asset_id"] for k in ("left_image", "right_image")], ["linen", "boil"])

    def test_stale_image_size(self):
        self.lesson.assets["linen"].width += 1
        with self.assertRaisesRegex(ValueError, "素材尺寸与原图不符 linen"):
            validate_inputs(self.lesson, self.theme, self.course, self.root)

    @patch.dict("os.environ", {"DEEPSEEK_API_KEY": "offline"})
    @patch("src.llm.deepseek_flash.urlopen")
    def test_model_receives_distinct_thumbnail_and_preview(self, request):
        request.return_value = BytesIO(b'{"choices":[{"finish_reason":"stop","message":{"content":"{}"}}]}')
        preview = self.root / "previews/comparison-images.png"
        photo = self.course / self.lesson.assets["linen"].path
        DeepSeekFlash()(Path("src/agents/page_designer/prompt.md"), {},
                        {"asset:example": photo, "sample:example": preview})
        content = json.loads(request.call_args.args[0].data)["messages"][1]["content"]
        self.assertEqual([content[i]["text"] for i in (1, 3)], ["asset:example", "sample:example"])
        images = [base64.b64decode(content[i]["image_url"]["url"].split(",")[1]) for i in (2, 4)]
        with Image.open(BytesIO(images[0])) as image:
            self.assertEqual((image.format, image.size), ("PNG", (512, 512)))
        self.assertEqual(images[1], preview.read_bytes())

    def test_formula_uses_primary_slot(self):
        lesson = Lesson.model_validate_json(Path("benchmarks/lessons/mathematics/content.json").read_bytes())
        page = lesson.pages[9]
        sample = next(s for s in self.theme.samples if s.sample_id == "law")
        choice = self.choice.model_copy(update={"page_id": page.page_id, "sample_id": sample.sample_id})

        def fill(prompt, data, previews):
            self.assertEqual(previews, {"sample:law": self.root / sample.preview})
            label = data["text_slots"]["label"]
            self.assertEqual(label["visual_role"], "primary_focus")
            self.assertEqual(label["font_size"], 47)
            self.assertIn("公式", label["content_guidance"])
            self.assertEqual(data["text_slots"]["body"]["visual_role"], "supporting")
            return {"bindings": {"label": page.sections[0].points[0], "body": "取 x₂ 大于 x₁，差值符号由 k 决定。"},
                    "assets": {}, "speaker_notes": "", "overrides": {"body": "由 k 决定"}}

        result = produce(lesson, page, choice, self.theme, sample, self.root, fill)
        self.assertEqual(result.bindings["label"], "y₂ − y₁ = k(x₂ − x₁)")
        self.assertEqual(result.overrides, {"body": "由 k 决定"})

    def test_design_order_and_candidate(self):
        self.lesson.pages = [self.page]
        for pages, error in [([], "缺页"), ([dict(self.choice.model_dump(), sample_id="cover-photo")], "候选")]:
            with self.assertRaisesRegex(ValueError, error):
                design(self.lesson, self.theme, self.root, self.course, lambda *_: {"pages": pages})

    def test_production_constraints(self):
        sample, = candidates(self.page, self.theme, self.lesson.assets)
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
                produce(self.lesson, self.page, self.choice, self.theme, sample, self.root, lambda *_: draft | change)

    def test_emphasis_is_local_and_preserves_text(self):
        sample, = candidates(self.page, self.theme, self.lesson.assets)
        text = {"left_title": "蒸发", "left_body": "只在液体表面。\n各种温度下可发生。",
                "right_title": "沸腾", "right_body": "达到沸点并持续吸热"}
        for phrase in ("只在液体表面。", "表面。\n各种温度", text["left_body"]):
            draft = {"bindings": text, "assets": {"left_image": "linen", "right_image": "boil"},
                     "speaker_notes": "", "overrides": {"left_title": "蒸发", "left_body": phrase,
                                                       "right_body": "持续吸热"}}
            result = produce(self.lesson, self.page, self.choice, self.theme, sample, self.root, lambda *_: draft)
            self.assertEqual(result.overrides, {"right_body": "持续吸热"})
            self.assertEqual(result.bindings["left_body"], text["left_body"])

    def test_duplicate_notes(self):
        original = self.page.speaker_notes
        for extra in ("", original, original.replace("，两者", "：两者"), "两者都吸热。"):
            self.assertEqual(merge_notes(original, extra), original)
        self.assertEqual(merge_notes(original, "追问海拔的影响。"), original + "\n追问海拔的影响。")
        self.assertEqual(merge_notes(original, original + "补充。"), original + "\n补充。")

    def test_table_caption_and_values(self):
        page = self.lesson.pages[9]
        sample, = candidates(page, self.theme, self.lesson.assets)
        choice = self.choice.model_copy(update={"page_id": page.page_id, "sample_id": sample.sample_id})
        draft = {"bindings": {"label": "读表提示", "body": "水温约为 98 ℃"},
                 "assets": {}, "speaker_notes": "", "overrides": {}}
        result = produce(self.lesson, page, choice, self.theme, sample, self.root, lambda *_: draft)
        self.assertEqual(result.bindings["label"], "课堂模拟记录")
        self.assertEqual(result.bindings["table"], page.table)
