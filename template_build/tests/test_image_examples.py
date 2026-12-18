"""留出样本。EXPECTED 仅供生成后的独立评分，不传给分析 Agent。"""
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.oxml import parse_xml
from pptx.oxml.ns import nsdecls
from pptx.util import Pt

from template_build.analyzer.manifest import _capacity
from template_build.extract import extract


EXPECTED = {
    1: {"a": "fixed"},
    2: {"a": "fixed"},
    3: {"a": "fixed", "b": "fixed"},
    4: {"a": "slots"},
    5: {"a": "slots"},
    6: {"a": "slots"},
    7: {"background": "review"},
    8: {"a": "review"},
}


def _png(image):
    stream = BytesIO()
    image.save(stream, format="PNG")
    stream.seek(0)
    return stream


def build(folder: Path) -> Path:
    """用同一份纸纹、重复月相及同位置不同小图检验跨页判断。"""
    deck = Presentation()
    deck.slide_width, deck.slide_height = Pt(960), Pt(540)
    paper = Image.new("RGB", (960, 540), "#fffaf0")
    draw = ImageDraw.Draw(paper)
    for y in range(18, 540, 24):
        draw.line((0, y, 960, y), fill="#e9e2d3")
    icon = Image.new("RGBA", (96, 96))
    draw = ImageDraw.Draw(icon)
    draw.ellipse((2, 2, 94, 94), fill="#008377")
    draw.line((22, 48, 41, 66, 74, 31), fill="white", width=10)
    moon = Image.new("RGB", (500, 500), "#102039")
    draw = ImageDraw.Draw(moon)
    draw.ellipse((50, 50, 450, 450), fill="#39475c")
    draw.pieslice((50, 50, 450, 450), -90, 90, fill="#ffebbe")
    for x, y, r in [(325, 225, 27), (352, 180, 12), (287, 360, 18)]:
        draw.ellipse((x - r, y - r, x + r, y + r), fill="#ecce96")

    small = (748, 96, 96, 96)
    full = (0, 0, 960, 540)

    def page(title, body, note, *pictures):
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        slide.notes_slide.notes_text_frame.text = note
        for image, box in pictures:
            slide.shapes.add_picture(_png(image), *map(Pt, box))
        for text, y, size, height in [(title, 120, 36, 68), (body, 224, 24, 230)]:
            frame = slide.shapes.add_textbox(Pt(54), Pt(y), Pt(360), Pt(height)).text_frame
            frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = Pt(0)
            frame.word_wrap = True
            run = frame.paragraphs[0].add_run()
            run.text = text
            run.font.name, run.font.size = "Microsoft YaHei", Pt(size)
            run.font.bold, run.font.color.rgb = size == 36, RGBColor.from_string("102039")
        return slide

    page("月相观察计划", "连续观察两周，每晚记录月亮的形状和朝向。",
         "讨论阴天如何处理缺失记录。", (icon, small))
    page("记录观测条件", "写下日期、时刻和地点，再标出视野中的参照物。",
         "让学生说明选取参照物的理由。", (paper, full))
    slide = page("检查观测记录", "交换记录，核对时间和方向是否完整。",
                 "请同桌指出需要补充的一项信息。", (paper, full), (icon, small))
    slide.shapes.add_shape(MSO_SHAPE.STAR_5_POINT, Pt(765), Pt(226), Pt(62), Pt(62))
    page("夜空中的月亮", "观察右图。月面亮区在左边还是右边？约占多大比例？",
         "先描述亮暗边界，再估算比例。", (moon, (440, 20, 500, 500)))
    page("画出亮暗边界", "对照右图画出月面轮廓，用阴影标出暗区。",
         "比对同伴画出的边界位置。", (moon, (480, 60, 420, 420)))
    page("哪一侧亮了", "对照右上角的小图，指出这次亮区的位置与上次有何不同。",
         "引导学生观察两图中亮区的朝向。", (moon.transpose(Image.Transpose.FLIP_LEFT_RIGHT), small))

    slide = page("估算月面亮区", "根据右侧月面图，估算亮区与暗区的面积比。", "请学生解释估算方法。")
    background = Image.new("RGB", paper.size, "white")
    background.paste(moon, (440, 20))
    _, rid = slide.part.get_or_add_image_part(_png(background))
    slide.element.cSld.insert(0, parse_xml(
        f'<p:bg {nsdecls("p", "a", "r")}><p:bgPr><a:blipFill><a:blip r:embed="{rid}"/>'
        '<a:stretch><a:fillRect/></a:stretch></a:blipFill></p:bgPr></p:bg>'))
    screen = Image.new("RGB", paper.size, "#edf5f8")
    draw = ImageDraw.Draw(screen)
    draw.rectangle((0, 0, 960, 58), fill="#102039")
    draw.text((36, 15), "MoonLab   /   Observation report     08", font_size=23, fill="white")
    draw.rounded_rectangle((440, 92, 912, 470), radius=20, fill="white")
    for i, (day, area) in enumerate([("Day", "Illuminated area"), ("5", "25%"), ("7", "50%"), ("9", "75%")]):
        draw.text((476, 140 + 75 * i), day, font_size=30, fill="#102039")
        draw.text((586, 140 + 75 * i), area, font_size=30, fill="#102039")
    page("解读观测报告", "从报告读出哪一天亮区占了一半，再比较前后的变化。",
         "请学生指出支持判断的具体读数。", (screen, full))

    for slide in deck.slides:
        for obj in slide.shapes:
            obj.name = f"对象 {obj.shape_id}"
    path = folder / "观月记录.pptx"
    deck.save(path)
    return path


class ImageExampleTests(unittest.TestCase):
    def test_native_evidence(self):
        with TemporaryDirectory() as folder:
            path = build(Path(folder))
            slides = extract(path)["slides"]
            deck = Presentation(path)
        self.assertEqual([s["slide_number"] for s in slides], list(EXPECTED))
        for n, slide in enumerate(slides, 1):
            with self.subTest(page=n):
                self.assertEqual(slide["warnings"], [])
                self.assertTrue(deck.slides[n - 1].notes_slide.notes_text_frame.paragraphs[0].runs[0].text)
                refs = {chr(97 + i) for i, obj in enumerate(slide["elements"]) if obj["type"] == "image"}
                if (slide["background"].get("fill") or {}).get("media"):
                    refs.add("background")
                self.assertEqual(refs, set(EXPECTED[n]))
                texts = [o for o in slide["elements"] if o["type"] == "text"]
                self.assertEqual(len(texts), 2)
                for text in texts:
                    capacity = _capacity(text)
                    self.assertLessEqual(len(text["text"]), capacity["line_chars"] * capacity["max_lines"])
        first = {s["slide_number"]: s["elements"][0] for s in slides}
        for a, b in [(2, 3), (4, 5)]:
            self.assertEqual(first[a]["media"], first[b]["media"])
        self.assertEqual(first[1]["position_pt"], first[6]["position_pt"])
        self.assertNotEqual(first[1]["media"], first[6]["media"])
        self.assertEqual(first[8]["position_pt"], [0, 0, 960, 540])
