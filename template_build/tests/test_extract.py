import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.oxml import parse_xml
from pptx.oxml.ns import qn
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Pt

from template_build.extract import extract


def reordered_deck(target):
    deck = Presentation()
    for i, color in enumerate(("FF0000", "00FF00", "0000FF"), 1):
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        fill = slide.background.fill
        fill.solid()
        fill.fore_color.rgb = RGBColor.from_string(color)
        slide.shapes.add_textbox(Pt(20), Pt(30), Pt(100), Pt(40)).text = f"第 {i} 页"
    deck.slides[0].element.set("show", "0")
    order = deck._element.sldIdLst
    order.insert(0, order[-1])
    deck.save(target)


class ExtractTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.source = Path(tmp.name) / "教学示例.pptx"

    def test_original_parts_and_hidden_slide(self):
        reordered_deck(self.source)
        pages = extract(self.source)["slides"]
        self.assertEqual([s["part"] for s in pages], [f"ppt/slides/slide{i}.xml" for i in (3, 1, 2)])
        self.assertEqual([s["elements"][0]["text"] for s in pages], ["第 3 页", "第 1 页", "第 2 页"])
        self.assertEqual([s["hidden"] for s in pages], [False, True, False])
        self.assertEqual([s["preview"] for s in pages], [f"previews/{i:02d}.png" for i in (1, 2, 3)])
        self.assertEqual(pages[1]["background"]["fill"]["color"]["value"], "FF0000")

    def test_nested_groups_and_local_coordinates(self):
        deck = Presentation()
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        outer = slide.shapes.add_group_shape()
        inner = outer.shapes.add_group_shape()
        text = inner.shapes.add_textbox(Pt(10), Pt(20), Pt(100), Pt(35))
        text.text = "组合"
        outer.left, outer.top, outer.width, outer.height = Pt(12), Pt(14), Pt(200), Pt(105)
        deck.save(self.source)
        item = extract(self.source)["slides"][0]["elements"][0]["children"][0]["children"][0]
        self.assertEqual(item["group_path"], [outer.shape_id, inner.shape_id])
        self.assertEqual(item["position_pt"], [12, 14, 200, 105])
        outer.rotation = 30
        deck.save(self.source)
        item = extract(self.source)["slides"][0]["elements"][0]["children"][0]["children"][0]
        self.assertIsNone(item["position_pt"])
        self.assertEqual(item["group_position_pt"], [10, 20, 100, 35])

    def test_warnings_and_inherited_layers(self):
        deck = Presentation()
        slide = deck.slides.add_slide(deck.slide_layouts[0])
        title, subtitle = slide.shapes
        title.name = subtitle.name = "同名"
        title.text = "题目"
        slide.element.append(OxmlElement("p:timing"))
        deck.save(self.source)
        data = extract(self.source)
        page = data["slides"][0]
        self.assertIn(page["layout"], data["layers"])
        self.assertIn(page["master"], data["layers"])
        self.assertEqual(len(page["elements"]), 2)
        self.assertIsNone(page["elements"][0]["font_size"])
        self.assertIsNotNone(page["elements"][0]["position_pt"])
        for message in ("重复", "字号", "首段", "备注", "动画"):
            self.assertIn(message, " ".join(page["warnings"]))

    def test_native_table_and_text_styles(self):
        deck = Presentation()
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        table = slide.shapes.add_table(2, 2, Pt(10), Pt(10), Pt(300), Pt(100)).table
        first = table.cell(0, 0)
        first.merge(table.cell(0, 1))
        first.text = "速度"
        run = first.text_frame.paragraphs[0].runs[0]
        run.font.size = Pt(22)
        run.font.bold = True
        run.font.name = "Arial"
        run.font.color.rgb = RGBColor.from_string("A1234B")
        deck.save(self.source)
        cells = extract(self.source)["slides"][0]["elements"][0]["cells"]
        self.assertEqual(cells[0][0]["merge"]["gridSpan"], "2")
        self.assertEqual(cells[0][1]["merge"]["hMerge"], "1")
        run = cells[0][0]["paragraphs"][0]["runs"][0]
        self.assertEqual((run["text"], run["font_size"], run["bold"]), ("速度", 22, True))
        self.assertEqual(run["color"]["value"], "A1234B")
        self.assertEqual(run["fonts"]["latin"], "Arial")

    def test_inline_formula_preserves_position_and_tokens(self):
        deck = Presentation()
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        text = slide.shapes.add_textbox(Pt(5), Pt(8), Pt(320), Pt(80))
        text.text = "位移"
        paragraph = text.element.find("{*}txBody/{*}p")
        paragraph.append(parse_xml(
            '<a14:m xmlns:a14="http://schemas.microsoft.com/office/drawing/2010/main" '
            'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math">'
            '<m:oMath><m:r><m:t>Δ</m:t></m:r><m:r><m:t>x</m:t></m:r></m:oMath></a14:m>'))
        text.text_frame.paragraphs[0].add_run().text = "的单位"
        deck.save(self.source)
        page = extract(self.source)["slides"][0]
        item = page["elements"][0]
        self.assertEqual(item["text"], "位移[公式]的单位")
        self.assertEqual(item["paragraphs"][0]["runs"][1]["math_tokens"], ["Δ", "x"])
        self.assertIn("原生公式", " ".join(page["warnings"]))

    def test_background_uses_master_relationships(self):
        deck = Presentation()
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        master = slide.slide_layout.slide_master
        stream = BytesIO()
        Image.new("RGB", (5, 5), "red").save(stream, format="PNG")
        media, rid = master.part.get_or_add_image_part(stream)
        bg = master.element.find("{*}cSld/{*}bg")
        bg.clear()
        fill = OxmlElement("a:blipFill")
        blip = OxmlElement("a:blip")
        blip.set(qn("r:embed"), rid)
        fill.append(blip)
        bg.append(OxmlElement("p:bgPr"))
        bg[0].append(fill)
        deck.save(self.source)
        background = extract(self.source)["slides"][0]["background"]
        self.assertEqual(background["source"], "master")
        self.assertEqual(background["fill"]["media"], str(media.partname).lstrip("/"))
