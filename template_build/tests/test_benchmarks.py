import json
import unittest
from collections import Counter
from pathlib import Path

from pptx import Presentation

from template_build.extract import extract


class BenchmarkTests(unittest.TestCase):
    def test_native_objects_and_known_slots(self):
        for theme, count in (("academic", 180), ("nature", 226), ("humanities", 173)):
            folder = Path("benchmarks/themes") / theme
            source = folder / "template.pptx"
            original = source.read_bytes()
            data = extract(source)
            self.assertEqual(source.read_bytes(), original)
            samples = json.loads((folder / "manifest.json").read_bytes())["samples"]
            self.assertEqual(data["size_pt"], [960, 540])
            self.assertEqual(len(data["slides"]), 24)
            self.assertEqual(sum(len(s["elements"]) for s in data["slides"]), count)
            types = Counter()
            for slide, page, sample in zip(Presentation(source).slides, data["slides"], samples, strict=True):
                number = sample["source_slide"]
                with self.subTest(theme=theme, page=number):
                    self.assertEqual(page["slide_number"], number)
                    self.assertEqual(page["preview"], f"previews/{number:02d}.png")
                    elements = page["elements"]
                    for shape, item in zip(slide.shapes, elements, strict=True):
                        self.assertEqual((item["id"], item["name"]), (shape.shape_id, shape.name))
                        if shape.has_text_frame and shape.text:
                            self.assertEqual(item["text"], shape.text)
                    for slot in sample["slots"].values():
                        matches = [e for e in elements if e["name"] == slot["object_name"]]
                        self.assertEqual(len(matches), 1, slot["object_name"])
                        obj = matches[0]
                        self.assertEqual(obj["type"], slot["type"])
                        types[obj["type"]] += 1
                        if obj["type"] == "text":
                            self.assertEqual(obj["font_size"], slot["font_size"])
                        elif obj["type"] == "image":
                            width, height = obj["position_pt"][2:]
                            self.assertAlmostEqual(width, slot["width_pt"], places=2)
                            self.assertAlmostEqual(height, slot["height_pt"], places=2)
                            self.assertAlmostEqual(obj["aspect_ratio"], slot["aspect_ratio"], places=4)
                        else:
                            self.assertEqual((obj["rows"], obj["columns"]), (slot["rows"], slot["columns"]))
            self.assertEqual(types, {"text": 106, "image": 8, "table": 1})
