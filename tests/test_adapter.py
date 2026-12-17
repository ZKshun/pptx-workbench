import json
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from src.agents.pipeline import run
from src.exporter.adapter import _page_request, build_request
from src.schemas import Lesson, Manifest, Production
from tests.test_pipeline import offline


class AdapterTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.course = Path("benchmarks/lessons/mathematics")
        self.theme = Path("benchmarks/themes/academic")
        self.folder = run(self.course, self.theme, Path(tmp.name), offline)
        self.path = self.folder / "production.json"
        self.draft = json.loads(self.path.read_bytes())

    def test_export_from_snapshot(self):
        raw = self.draft["pages"][13]
        raw["overrides"] = {"body": raw["bindings"]["body"][:2]}
        self.path.write_text(json.dumps(self.draft), encoding="utf-8")
        request = build_request(self.folder)
        self.assertEqual(request["template"], str((self.theme / "template.pptx").resolve()))
        page = request["pages"][13]
        self.assertEqual(page["source_slide"], 9)
        self.assertEqual(page["images"]["image"], {
            "path": str((self.course / "assets/meet.png").resolve()),
            "width": 900, "height": 900, "fit": "contain", "description": "两直线交于 (2, 2)"})
        self.assertEqual(page["texts"], raw["bindings"])
        self.assertEqual(page["bold"], raw["overrides"])
        self.assertEqual(page["speaker_notes"], raw["speaker_notes"])
        self.assertEqual(request["pages"][4]["tables"]["table"], self.draft["pages"][4]["bindings"]["table"])

    def test_map_slot_names_to_native_objects(self):
        lesson = Lesson.model_validate_json((self.folder / "content.json").read_bytes())
        theme = Manifest.model_validate_json((self.folder / "manifest.json").read_bytes())
        page = Production.model_validate(self.draft["pages"][13])
        sample = next(s for s in theme.samples if s.sample_id == page.sample_id)
        sample.slots["body"].object_name = "右侧说明"
        sample.slots["image"].object_name = "左图"
        page.overrides = {"body": page.bindings["body"][:2]}
        result = _page_request(page, lesson.pages[13], sample, lesson, self.course.resolve())
        self.assertEqual(result["texts"]["右侧说明"], page.bindings["body"])
        self.assertEqual(result["bold"], {"右侧说明": page.overrides["body"]})
        self.assertIn("左图", result["images"])

    def test_inconsistent_production(self):
        for reason, change in [
            ("页序", {"page_id": "p15"}),
            ("主题", {"theme_version": "0"}),
            ("样板", {"sample_id": "missing"}),
            ("素材", {"assets": {"image": "slope"}}),
            ("槽位", {"bindings": {"title": "仅标题"}}),
            ("强调", {"overrides": {"body": "不存在的短语"}}),
        ]:
            with self.subTest(reason=reason):
                draft = deepcopy(self.draft)
                draft["pages"][13].update(change)
                self.path.write_text(json.dumps(draft), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, reason):
                    build_request(self.folder)

    def test_changed_theme_fingerprint(self):
        path = self.folder / "model.json"
        metadata = json.loads(path.read_bytes())
        metadata["theme_sha256"] = "stale"
        path.write_text(json.dumps(metadata), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "主题.*指纹"):
            build_request(self.folder)
