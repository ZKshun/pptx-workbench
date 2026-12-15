import posixpath
import unittest
from hashlib import sha256
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

from src.schemas import Manifest


class ThemeTests(unittest.TestCase):
    def test_theme_images_are_independent(self):
        originals = {sha256(p.read_bytes()).digest(): p
                     for p in Path("benchmarks/lessons").glob("*/assets/**/*") if p.is_file()}
        self.assertTrue(originals)
        for path in Path("benchmarks/themes").glob("*/manifest.json"):
            with self.subTest(theme=path.parent.name):
                manifest = Manifest.model_validate_json(path.read_bytes())
                with ZipFile(path.parent / manifest.template_file) as pptx:
                    media = {sha256(pptx.read(name)).digest() for name in pptx.namelist()
                             if name.startswith("ppt/media/") and not name.endswith("/")}
                previews = {sha256((path.parent / s.preview).read_bytes()).digest() for s in manifest.samples}
                reused = [str(p) for digest, p in originals.items() if digest in media or digest in previews]
                self.assertEqual(reused, [], "主题包复用了课程原图")
                self.assertFalse((path.parent / "assets").exists(), "示例图只保留在模板内")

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
                            self.assertTrue(slot.visual_role and slot.content_guidance)
                            if slot.type == "table":
                                self.assertEqual(len(shape.findall(".//{*}tr")), slot.rows)
                                self.assertEqual(len(shape.findall(".//{*}gridCol")), slot.columns)
                            elif slot.type == "text":
                                run = shape.find("{*}txBody/{*}p/{*}r/{*}rPr")
                                self.assertEqual(slot.font_size, int(run.get("sz")) / 100)
                            else:
                                self.assertTrue(shape.tag.endswith("}pic"))
                                self.assertIsNotNone(shape.find(".//{*}blip"))
                                size = shape.find("{*}spPr/{*}xfrm/{*}ext")
                                self.assertAlmostEqual(slot.width_pt, int(size.get("cx")) / 12700, places=2)
                                self.assertAlmostEqual(slot.height_pt, int(size.get("cy")) / 12700, places=2)
                                self.assertAlmostEqual(slot.aspect_ratio, slot.width_pt / slot.height_pt, places=4)
