import posixpath
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pypdfium2 as pdfium
from PIL import Image

from shared.exporter import page_request
from shared.render import render_pdf
from src.exporter.export import export, write_pptx
from src.schemas import Manifest


def example(sample, index):
    page = {"page_id": str(index), "source_slide": sample.source_slide, "texts": {},
            "images": {}, "tables": {}, "bold": {}, "speaker_notes": f"备注 {index}\n讲解与小结"}
    for key, slot in sample.slots.items():
        name = slot.object_name
        if slot.type == "text":
            page["texts"][name] = f"{index} 重点 & <{key}>"
            if slot.visual_role == "supporting":
                page["bold"][name] = "重点"
        elif slot.type == "table":
            page["tables"][name] = [[f"{r}-{c}" for c in range(slot.columns)] for r in range(slot.rows - 1)]
        elif slot.type == "image":
            page["images"][name] = {
                "path": "benchmarks/lessons/mathematics/assets/meet.png",
                "width": 900, "height": 900, "description": "交点", "fit": "cover" if index % 2 else "contain",
            }
    return page


def text(node):
    return "".join(t.text or "" for t in node.findall(".//{*}t"))


class ExportTests(unittest.TestCase):
    def test_shared_request_checks_explicit_image_slot(self):
        manifest = Manifest.model_validate_json(Path("benchmarks/themes/academic/manifest.json").read_bytes())
        sample = next(s for s in manifest.samples if s.required_image_count == 1)
        sample.slots["image"].object_name = "试填主图"
        bindings = {k: k for k in sample.slots if k != "image"}
        image = example(sample, 1)["images"]["试填主图"]
        request = page_request("normal", sample, bindings, {"image": image}, {}, "试填")
        self.assertEqual(request["images"], {"试填主图": image})
        for images in ({}, {"left_image": image}, {"image": image, "extra": image}):
            with self.assertRaisesRegex(ValueError, "槽位"):
                page_request("normal", sample, bindings, images, {}, "试填")

    def test_optional_document_properties(self):
        theme = Path("benchmarks/themes/academic")
        sample = Manifest.model_validate_json((theme / "manifest.json").read_bytes()).samples[0]
        with TemporaryDirectory() as tmp:
            source, target = Path(tmp) / "minimal.pptx", Path(tmp) / "output.pptx"
            with ZipFile(theme / "template.pptx") as original, ZipFile(source, "w") as deck:
                for part in original.namelist():
                    raw = original.read(part)
                    if part in ("docProps/app.xml", "docProps/core.xml"):
                        root = ET.fromstring(raw)
                        root.clear()
                        raw = ET.tostring(root)
                    deck.writestr(part, raw)
            write_pptx({"template": str(source), "title": "试填", "pages": [example(sample, 0)]}, target)
            with ZipFile(target) as deck:
                self.check_parts(deck, 1)

    def test_render_pdf_reuses_open_document(self):
        with pdfium.PdfDocument.new() as pdf, TemporaryDirectory() as tmp:
            pdf.new_page(800, 400).close()
            previews = Path(tmp) / "previews"
            with self.assertRaisesRegex(ValueError, "页数"):
                render_pdf(pdf, 2, previews)
            render_pdf(pdf, 1, previews)
            self.assertEqual(len(pdf), 1)
            with Image.open(previews / "01.png") as image:
                self.assertEqual(image.size, (1600, 800))

    def test_native_samples(self):
        for path in Path("benchmarks/themes").glob("*/manifest.json"):
            with self.subTest(theme=path.parent.name), TemporaryDirectory() as tmp:
                theme = Manifest.model_validate_json(path.read_bytes())
                samples = [*reversed(theme.samples), theme.samples[0]]
                pages = [example(s, i) for i, s in enumerate(samples)]
                file = Path(tmp) / "样板 试填.pptx"
                write_pptx({"template": str((path.parent / theme.template_file).resolve()),
                            "title": "样板试填", "pages": pages}, file)
                with ZipFile(file) as z:
                    self.check_parts(z, len(pages))
                    refs = ET.fromstring(z.read("ppt/_rels/presentation.xml.rels"))
                    slides = {r.get("Id"): r.get("Target") for r in refs}
                    order = ET.fromstring(z.read("ppt/presentation.xml")).find("{*}sldIdLst")
                    for node, page in zip(order, pages, strict=True):
                        ref = node.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
                        self.check_slide(z, posixpath.basename(slides[ref]), page)

    def check_parts(self, z, count):
        self.assertEqual(sum(p.startswith("ppt/notesSlides/notesSlide") for p in z.namelist()), count)
        for part in z.namelist():
            if not part.endswith(".rels"):
                continue
            base = posixpath.dirname(posixpath.dirname(part))
            if part != "_rels/.rels":
                self.assertIn(posixpath.join(base, posixpath.basename(part)[:-5]), z.NameToInfo)
            for rel in ET.fromstring(z.read(part)):
                if rel.get("TargetMode") != "External":
                    target = posixpath.normpath(posixpath.join(base, rel.get("Target")))
                    self.assertIn(target.lstrip("/"), z.NameToInfo)

    def check_slide(self, z, filename, page):
        slide = ET.fromstring(z.read("ppt/slides/" + filename))
        rels = ET.fromstring(z.read("ppt/slides/_rels/" + filename + ".rels"))
        notes = next(r.get("Target") for r in rels if r.get("Type").endswith("/notesSlide"))
        body = ET.fromstring(z.read(posixpath.normpath("ppt/slides/" + notes))).find(
            ".//{*}ph[@type='body']/../../../{*}txBody")
        self.assertEqual([text(p) for p in body.findall("{*}p")], page["speaker_notes"].splitlines())
        shapes = {s.find(".//{*}cNvPr").get("name"): s for s in list(slide.find(".//{*}spTree"))[2:]}
        for name, value in page["texts"].items():
            self.assertEqual(text(shapes[name]), value)
            if name in page["bold"]:
                runs = shapes[name].findall(".//{*}r")
                run = next(r for r in runs if text(r) == "重点")
                self.assertEqual(run.find("{*}rPr").get("b"), "1")
        for name, rows in page["tables"].items():
            table = [[text(c) for c in tr.findall("{*}tc")] for tr in shapes[name].findall(".//{*}tr")]
            self.assertEqual(table, rows)
        for name, image in page["images"].items():
            shape = shapes[name]
            self.assertIsNotNone(shape.find(".//{*}blip"))
            if image["fit"] == "contain":
                self.assertIsNone(shape.find(".//{*}srcRect"))
                size = shape.find(".//{*}xfrm/{*}ext")
                self.assertEqual(size.get("cx"), size.get("cy"))
            else:
                self.assertIsNotNone(shape.find(".//{*}srcRect"))

    def test_render_failure_keeps_previous_export(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            output = folder / "presentation.pptx"
            output.write_bytes(b"old")
            (folder / "previews").mkdir()
            with patch("src.exporter.export.build_request", return_value={"pages": []}), \
                    patch("src.exporter.export.write_pptx"), \
                    patch("src.exporter.export.render", side_effect=RuntimeError("渲染失败")):
                with self.assertRaisesRegex(RuntimeError, "渲染失败"):
                    export(folder)
            self.assertEqual(output.read_bytes(), b"old")
            self.assertEqual(set(folder.iterdir()), {output, folder / "previews"})
