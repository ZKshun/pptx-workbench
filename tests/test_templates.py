import posixpath
import unittest
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

from src.schemas import Manifest


class ThemeTests(unittest.TestCase):
    def test_native_slots_and_previews(self):
        roots = sorted(Path("benchmarks/themes").glob("*/manifest.json"))
        baseline = {"academic", "nature", "humanities"}
        self.assertTrue(baseline.issubset({path.parent.name for path in roots}))
        for path in roots:
            manifest = Manifest.model_validate_json(path.read_bytes())
            self.assertEqual(manifest.theme_id, path.parent.name)
            if manifest.theme_id in baseline:
                self.assertEqual(len(manifest.samples), 24)
            with ZipFile(path.parent / manifest.template_file) as pptx:
                presentation = ElementTree.fromstring(pptx.read("ppt/presentation.xml"))
                rels = ElementTree.fromstring(pptx.read("ppt/_rels/presentation.xml.rels"))
                targets = {r.get("Id"): posixpath.normpath(posixpath.join("/ppt", r.get("Target"))).lstrip("/")
                           for r in rels if r.get("Type").endswith("/slide")}
                slides = [targets[node.attrib["{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"]]
                          for node in presentation.findall("{*}sldIdLst/{*}sldId")]
                self.assertEqual([s.source_slide for s in manifest.samples], list(range(1, len(slides) + 1)))
                for sample in manifest.samples:
                    with self.subTest(theme=manifest.theme_id, sample=sample.sample_id):
                        png = (path.parent / sample.preview).read_bytes()
                        self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
                        slide = ElementTree.fromstring(pptx.read(slides[sample.source_slide - 1]))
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
