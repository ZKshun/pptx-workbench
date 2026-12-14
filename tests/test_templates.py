import unittest
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

from src.schemas import Manifest


class ThemeTests(unittest.TestCase):
    def test_native_slots_and_previews(self):
        roots = sorted(Path("benchmarks/themes").glob("*/manifest.json"))
        self.assertEqual(len(roots), 3)
        for path in roots:
            manifest = Manifest.model_validate_json(path.read_bytes())
            self.assertEqual(manifest.theme_id, path.parent.name)
            self.assertEqual([s.source_slide for s in manifest.samples], list(range(1, 25)))
            with ZipFile(path.parent / manifest.template_file) as pptx:
                for sample in manifest.samples:
                    with self.subTest(theme=manifest.theme_id, sample=sample.sample_id):
                        png = (path.parent / sample.preview).read_bytes()
                        self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
                        slide = ElementTree.fromstring(pptx.read(f"ppt/slides/slide{sample.source_slide}.xml"))
                        shapes = list(slide.find(".//{*}spTree"))[2:]
                        names = [s.find(".//{*}cNvPr").get("name") for s in shapes]
                        for slot in sample.slots.values():
                            self.assertEqual(names.count(slot.object_name), 1)
                            shape = shapes[names.index(slot.object_name)]
                            if slot.type == "table":
                                self.assertEqual(len(shape.findall(".//{*}tr")), slot.rows)
                                self.assertEqual(len(shape.findall(".//{*}gridCol")), slot.columns)
                            elif slot.type == "text":
                                self.assertIsNotNone(shape.find("{*}txBody"))
                            else:
                                self.assertTrue(shape.tag.endswith("}pic"))
                                self.assertIsNotNone(shape.find(".//{*}blip"))
