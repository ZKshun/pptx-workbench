import json
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from PIL import Image

from template_build.analyzer.context import comparison_groups, prepare, review_image_conflicts
from template_build.extract import extract


class ContextTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        theme = Path("benchmarks/themes/academic")
        cls.data = extract(theme / "template.pptx")
        cls.samples = json.loads((theme / "manifest.json").read_bytes())["samples"]

    def test_blind_context_includes_neighbors_and_preserves_mapping(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        slide = deepcopy(self.data["slides"][19])
        source = "private-answer"
        slide["elements"][0]["name"] = source
        media = {"name": source, "id": 501, "type": "image", "media": source}
        slide["background"] = {"source": "master", "fill": {"type": "blipFill", "media": source}}
        slide["warnings"] = [f"{source} (ID 2) 含原生公式，预览可能缺失", f"对象名称缺失或重复 '{source}'，共 2 个"]
        layers = {slide["layout"]: {"elements": [media]}, slide["master"]: {"elements": []}}
        slides = []
        for i in range(1, 27):
            page = deepcopy(slide)
            page.update(slide_number=i, preview=f"{i}.png")
            page["elements"][0]["text"] = f"标题 {i}"
            Image.new("RGB", (200, 100)).save(folder / page["preview"])
            slides.append(page)
        slides[0]["elements"].extend([dict(type="group", position_pt=None, children=[media])] * 23)
        results = prepare(dict(slides=slides, layers=layers, size_pt=self.data["size_pt"]), folder, folder)
        payload, previews, refs = results[1]
        self.assertNotIn(source, json.dumps(payload))
        self.assertNotIn("ID 2", str(payload))
        self.assertEqual(payload["layers"]["layout"][0]["source"], "layout")
        self.assertEqual(payload["background"]["source"], "master")
        self.assertIs(refs["a"], slides[0]["elements"][0])
        self.assertEqual(refs["a"]["name"], source)
        self.assertEqual(payload["objects"][-1]["ref"], "aa")
        self.assertEqual(payload["objects"][0]["repeat"], {"pages": 26, "changed": True})
        self.assertFalse(payload["objects"][1]["repeat"]["changed"])
        self.assertEqual(previews["page"], folder / "1.png")
        self.assertNotEqual(previews["overview"], results[25][1]["overview"])
        self.assertEqual(results[24][0]["overview_pages"][-1], 25)
        self.assertEqual(results[25][0]["overview_pages"], [24, 25, 26])
        with Image.open(previews["overview"]) as sheet:
            sheet.verify()

    def test_image_geometry_and_byte_identity_are_anonymous(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        Image.new("RGB", (100, 50)).save(folder / "page.png")
        slide = self.data["slides"][0]
        slides = []
        with ZipFile(folder / "source.pptx", "w") as deck:
            for n, content in enumerate((b"same", b"same", b"different"), 1):
                media = f"ppt/media/private-{n}.png"
                deck.writestr(media, content)
                picture = dict(type="image", media=media, position_pt=[0, 0, 50, 50], id=501, name="private")
                text = dict(type="text", text="说明", position_pt=[25, 0, 50, 50])
                elements = [text, picture] if n == 2 else [picture, text]
                slides.append(dict(slide, slide_number=n, elements=elements, preview="page.png"))
        inputs = prepare(dict(self.data, slides=slides, size_pt=[100, 50]), folder, folder)
        image = inputs[1][0]["objects"][0]
        self.assertEqual(image["source"], "slide")
        self.assertEqual((image["area_ratio"], image["text_overlap_ratio"]), (0.5, 0.5))
        self.assertEqual(image["same_image_on"], [{"slide_number": 2, "ref": "b"}])
        self.assertEqual(inputs[3][0]["objects"][0]["same_image_on"], [])
        self.assertEqual(image["repeat"], {"pages": 3, "changed": True})
        self.assertNotRegex(json.dumps(inputs[1][0]), r'private|ppt/media|"id"|[a-f0-9]{64}')

    def test_conflicting_fixed_picture_needs_confirmation(self):
        picture = dict(type="image", ref="a", same_image_on=[dict(slide_number=2, ref="b")])
        inputs = {1: ({"objects": [picture]}, {}, {}), 2: ({"objects": []}, {}, {})}
        fixed = dict(slots=[], fixed=[{"ref": "a"}], issues=[])
        other = dict(slots=[{"ref": "a"}], fixed=[], issues=[])
        records = {1: dict(sample={"source_slide": 1}, analysis=fixed),
                   2: dict(sample={"source_slide": 2}, analysis=other)}
        self.assertEqual(review_image_conflicts(inputs, records), set())
        other["slots"].append({"ref": "b"})
        confirmed = deepcopy(records)
        confirmed[1]["correction"] = {"reason": "人工确认本页裁切后只保留纹理"}
        self.assertEqual(review_image_conflicts(inputs, records), {1})
        self.assertIsNone(records[1]["sample"])
        self.assertTrue(fixed["issues"][0]["blocks_trial"])
        self.assertIsNotNone(records[2]["sample"])
        self.assertEqual(review_image_conflicts(inputs, confirmed), {1})
        self.assertFalse(confirmed[1]["analysis"]["issues"][0]["blocks_trial"])
        self.assertIsNotNone(confirmed[1]["sample"])
        self.assertEqual(review_image_conflicts(inputs, confirmed), set())

    def test_comparison_respects_shape_and_uses_geometry_intent_or_hint(self):
        data = deepcopy(self.data)
        samples = deepcopy(self.samples[12:16])
        samples[0]["similar_slides"] = [14]
        for n, use, offset in ((25, "总结", 8), (26, "观察", 80)):
            page = deepcopy(data["slides"][15])
            page["slide_number"] = n
            for obj in page["elements"]:
                obj["position_pt"][0] += offset
                obj["text"] = "另一门课程"
            data["slides"].append(page)
            samples.append(dict(samples[3], source_slide=n, suitable_for=[use]))
        self.assertEqual(comparison_groups(data, samples), [[15, 16, 25]])
        samples[-1]["similar_slides"] = [25]
        self.assertEqual(comparison_groups(data, samples[::-1]), [[15, 16, 25, 26]])
        self.assertEqual(comparison_groups(data, []), [])
