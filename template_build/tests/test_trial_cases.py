import json
import unittest
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from src.schemas import Manifest
from src.tools.templates import fits
from template_build.trial_cases import build_cases


def samples(theme):
    return Manifest.model_validate_json((Path("benchmarks/themes") / theme / "manifest.json").read_bytes()).samples


class TrialCaseTests(unittest.TestCase):
    def test_full_inventory_uses_72_real_examples_and_165_cases(self):
        wraps = set()
        for theme in ("academic", "humanities", "nature"):
            inventory = {s.sample_id: s for s in samples(theme)}
            cases = build_cases(inventory.values())
            self.assertEqual(Counter(c["kind"] for c in cases), dict(normal=24, limit=24, alternate=7))
            self.assertEqual(len({c["case_id"] for c in cases}), 55)
            self.assertEqual({c["sample_id"] for c in cases if c["kind"] == "normal"}, inventory.keys())
            self.assertEqual(json.loads(json.dumps(cases)), cases)
            for case in cases:
                sample = inventory[case["sample_id"]]
                self.assertTrue(case["lesson_id"])
                self.assertEqual(case["bindings"].keys() | case["images"].keys(), sample.slots.keys())
                for key, value in case["bindings"].items():
                    slot = sample.slots[key]
                    if key == "table":
                        self.assertEqual(len(value), 6 if case["kind"] == "limit" else 5)
                        self.assertTrue(all(len(row) == 3 for row in value))
                        continue
                    self.assertTrue(fits(value, slot))
                    if case["kind"] == "limit":
                        info = case["measures"][key]
                        self.assertEqual(info["estimated_lines"], slot.max_lines)
                        self.assertGreaterEqual(info["fill_ratio"], 0.85)
                        if slot.max_lines > 1:
                            wraps.add(info["wrap"])
        self.assertEqual(wraps, {"explicit", "natural"})

    def test_butterfly_replay_changes_only_image_fit(self):
        sample = samples("academic")[12]
        preferred = {sample.sample_id: ("chinese", "p08")}
        normal, limit, alternate = build_cases([sample], preferred=preferred)
        self.assertEqual(normal["bindings"]["title"], "两幅春景怎样切换")
        self.assertEqual(normal["assets"], dict(left_image="grass", right_image="blossom"))
        self.assertIn("蝴蝶", normal["focus"]["left_image"])
        self.assertEqual(normal["images"], limit["images"])
        self.assertNotEqual(limit["bindings"]["left_body"], limit["bindings"]["right_body"])
        self.assertEqual(normal["bindings"], alternate["bindings"])
        for key, image in normal["images"].items():
            self.assertEqual(image["fit"], "cover")
            self.assertEqual(alternate["images"][key], image | {"fit": "contain"})
        self.assertEqual(build_cases([sample], preferred=preferred), [normal, limit, alternate])
        with self.assertRaisesRegex(ValueError, "不适配"):
            build_cases([sample], preferred={sample.sample_id: ("chinese", "p01")})

    def test_unmatched_layout_uses_independent_examples_without_claiming_a_lesson(self):
        sample = samples("academic")[12]
        with TemporaryDirectory() as folder:
            cases = build_cases([sample], Path(folder))
        for case in cases:
            self.assertIsNone(case["lesson_id"])
            self.assertIn("缺真实教学案例", case["untested"])
            self.assertEqual(len(set(case["assets"].values())), 2)
            for image in case["images"].values():
                self.assertTrue(Path(image["path"]).is_relative_to("benchmarks/lessons"))
                self.assertTrue(Path(image["path"]).is_file())
