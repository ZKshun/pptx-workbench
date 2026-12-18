import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from pptx import Presentation
from pptx.util import Pt

from shared.exporter import write_pptx
from template_build.trial_checks import check_native


class NativeTrialTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.source = Path("benchmarks/themes/academic/template.pptx")
        cls.deck = Path(tmp.name) / "试填.pptx"
        cls.changed = Path(tmp.name) / "变更.pptx"
        assets = Path("benchmarks/lessons/chinese/assets")
        table = dict(page_id="短表", source_slide=19, texts={"title": "温度", "body": "观察", "label": "变化"},
                     tables={"table": [["时间", "温度", "气泡"], ["1", "20", "无"]]},
                     images={}, bold={}, speaker_notes="保留两行")
        cover = dict(page_id="裁切", source_slide=13, speaker_notes="分组\n讨论", tables={},
                     texts={"title": "两幅春景", "left_title": "春草", "left_body": "观察草尖和蝴蝶",
                            "right_title": "春花", "right_body": "观察桃花和蜂"},
                     images={key: dict(path=str(assets / file), width=617, height=617, fit="cover",
                                       description=key)
                             for key, file in (("left_image", "grass.jpg"), ("right_image", "blossom.jpg"))},
                     bold={"left_body": "草尖"})
        contain = deepcopy(cover)
        contain["page_id"] = "完整显示"
        contain["images"]["left_image"]["fit"] = "contain"
        del contain["images"]["right_image"]
        del contain["texts"]["right_title"]
        cls.pages = [table, cover, contain]
        write_pptx(dict(template=str(cls.source.resolve()), title="验证", pages=cls.pages), cls.deck)

    def test_reordered_pages_short_table_bold_and_both_fits(self):
        self.assertEqual(check_native(self.source, self.deck, self.pages), [[], [], []])

    def test_changed_text_swapped_pictures_stale_row_and_notes(self):
        expected = deepcopy(self.pages)
        expected[0]["tables"]["table"].pop()
        expected[0]["speaker_notes"] = "只保留表头"
        expected[1]["texts"]["left_title"] = "不同标题"
        pictures = expected[1]["images"]
        pictures["left_image"], pictures["right_image"] = pictures["right_image"], pictures["left_image"]
        issues = check_native(self.source, self.deck, expected)
        self.assertEqual({i["code"] for i in issues[0]}, {"table", "notes"})
        self.assertEqual({(i["code"], i["object_name"]) for i in issues[1]},
                         {("image", "left_image"), ("image", "right_image"), ("text", "left_title")})
        self.assertEqual(issues[2], [])
        self.assertTrue(all(i["status"] == "blocked" for row in issues for i in row))

    def test_unexpected_layout_font_and_fixed_object_changes(self):
        deck = Presentation(self.deck)
        first, second, third = [{s.name: s for s in slide.shapes} for slide in deck.slides]
        first["body"].text_frame.paragraphs[0].runs[0].font.size = Pt(5)
        second["left_body"].text_frame.paragraphs[0].runs[1].font.bold = False
        second["left_image"].crop_top = 0
        third["left_image"].left += Pt(10)
        third["right_title"].text = "固定文字被覆盖"
        third["right_image"].width += Pt(5)
        deck.save(self.changed)
        issues = check_native(self.source, self.changed, self.pages)
        self.assertEqual([{i["code"] for i in row} for row in issues],
                         [{"font"}, {"bold", "image_fit"}, {"image_fit", "fixed"}])
        self.assertEqual({i["object_name"] for i in issues[2] if i["code"] == "fixed"},
                         {"right_title", "right_image"})

    def test_broken_internal_relationship_blocks_file(self):
        with ZipFile(self.deck) as original, ZipFile(self.changed, "w") as damaged:
            for part in original.namelist():
                if part != "ppt/media/lesson-1.jpg":
                    damaged.writestr(part, original.read(part))
        issues = check_native(self.source, self.changed, self.pages)
        self.assertEqual(len(issues), len(self.pages))
        for row in issues:
            self.assertEqual(row[0]["code"], "package")
            self.assertEqual(row[0]["status"], "blocked")
            self.assertIn("lesson-1.jpg", row[0]["problem"])

    def test_original_image_cannot_prove_replacement(self):
        page = deepcopy(self.pages[1])
        original = next(s for s in Presentation(self.source).slides[12].shapes if s.name == "left_image")
        path = self.changed.with_suffix("." + original.image.ext)
        path.write_bytes(original.image.blob)
        width, height = original.image.size
        page["images"]["left_image"].update(path=str(path), width=width, height=height)
        write_pptx(dict(template=str(self.source.resolve()), title="原图对照", pages=[page]), self.changed)
        findings = check_native(self.source, self.changed, [page])[0]
        self.assertEqual([(i["status"], i["object_name"], i["code"]) for i in findings],
                         [("review", "left_image", "same_image")])
