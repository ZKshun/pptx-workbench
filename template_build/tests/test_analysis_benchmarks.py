"""用人工槽位回放三套主题，离线检验映射、容量和课程覆盖，不测模型识别准确率。"""

import json
import shutil
import unittest
from pathlib import Path
from string import ascii_lowercase
from tempfile import TemporaryDirectory

from src.schemas import Manifest, Sample
from template_build.analyzer.agent import INTENTS, check_page
from template_build.evaluate import evaluate
from template_build.extract import extract
from template_build.parse import _preview_digest
from template_build.storage import digest


def reference_page(slide: dict, sample: Sample):
    labels = list(ascii_lowercase) + ["a" + c for c in ascii_lowercase]
    refs = dict(zip(labels, slide["elements"]))
    by_name = {obj["name"]: ref for ref, obj in refs.items()}
    slots = [{"ref": by_name[s.object_name], "key": k, "visual_role": s.visual_role,
              "content_guidance": s.content_guidance} for k, s in sample.slots.items()]
    used = {s["ref"] for s in slots}
    groups = []
    for slot in slots:
        if slot["key"].endswith("body"):
            prefix = slot["key"].removesuffix("body")
            members = [s["ref"] for s in slots if s["key"].startswith(prefix) and s["key"] != "title"]
            groups.append({"refs": members, "reading_order": len(groups) + 1})
    bodies = [k for k in sample.slots if k.endswith("body")]
    return {
        "slide_number": sample.source_slide, "name": sample.name,
        "page_category": "内容", "layout_type": sample.name, "style": "基准回放",
        "content_structure": sample.content_structure,
        "image_checks": [{"ref": ref, "keep_on_topic_change": False, "reason": "原课插图需随主题更换"}
                         for ref, obj in refs.items() if obj["type"] == "image"],
        "intent_checks": [{"intent": intent, "slots": ["table", *bodies] if intent == "数据" else bodies,
                           "example": "比较实验结果，解释不同材料的吸水量差异"}
                          for intent in sample.suitable_for],
        "groups": groups,
        "slots": slots,
        "fixed": [{"ref": ref, "supports": [], "reason": "固定装饰或序号"}
                  for ref in refs if ref not in used],
        "review": [], "issues": [], "exclude_reason": "", "limitations": [], "trial_checks": [],
    }, refs


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


class AnalysisBenchmarks(unittest.TestCase):
    def replay(self, theme):
        folder = Path(self.enterContext(TemporaryDirectory()))
        run = folder / "analyses" / "reference-replay"
        (run / "pages").mkdir(parents=True)
        (folder / "previews").mkdir()
        reference = Manifest.model_validate_json((theme / "manifest.json").read_bytes())
        source = folder / "source.pptx"
        shutil.copyfile(theme / reference.template_file, source)
        samples = []
        data = extract(source)
        save(folder / "structure.json", data)
        for slide, sample in zip(data["slides"], reference.samples, strict=True):
            number = slide["slide_number"]
            analysis, refs = reference_page(slide, sample)
            page = check_page(analysis, slide, refs, len(reference.samples))
            self.assertIsNotNone(page["sample"], (theme.name, number, page["analysis"]["issues"]))
            new = Sample.model_validate(page["sample"])
            self.assertEqual(new.source_slide, number)
            self.assertEqual(new.section_count, sample.section_count)
            self.assertEqual(new.required_image_count, sample.required_image_count)
            self.assertCountEqual(new.supported_elements, sample.supported_elements)
            self.assertEqual({k: s.object_name for k, s in new.slots.items()},
                             {k: s.object_name for k, s in sample.slots.items()})
            samples.append(new)
            shutil.copyfile(theme / sample.preview, folder / slide["preview"])
            save(run / "pages" / f"{number:02d}.json", page)
        draft = reference.model_copy(update={"samples": samples, "template_file": "source.pptx"})
        save(run / "manifest.draft.json", draft.model_dump())
        save(run / "plan.json", {"analysis_complete": True, "ready_for_trial": True})
        hashes = {"source_sha256": digest(source), "structure_sha256": digest(folder / "structure.json"),
                  "previews_sha256": _preview_digest(folder / "previews", len(samples))}
        save(run / "run.json", dict(status="completed", analysis_id=run.name, task_id=folder.name,
                                    config={"inputs": hashes}))
        return run

    def test_reference_replay_through_v1_candidates(self):
        fixed = 0
        for name in ("academic", "humanities", "nature"):
            with self.subTest(theme=name):
                theme = Path("benchmarks/themes") / name
                report = evaluate(self.replay(theme), theme)
                self.assertEqual(report["expected"], 115)
                self.assertEqual(report["precision"], 1)
                self.assertEqual(report["recall"], 1)
                self.assertEqual(report["fixed_text_mistakes"], [])
                self.assertEqual(report["body_order_errors"], [])
                self.assertEqual(report["role_errors"], [])
                self.assertEqual(report["slot_key_errors"], [])
                self.assertEqual(report["intent_changes"], [])
                for field in ("image_expected", "image_predicted", "image_hits"):
                    self.assertEqual(report[field], 8)
                self.assertEqual(report["compression_risk"], [])
                self.assertEqual(sum(c["pages"] for c in report["courses"].values()), 78)
                fixed += report["fixed_text"]
                self.assertEqual(report["coverage_before"], 78)
                lost = ["mathematics/p01"] if name == "humanities" else []
                self.assertEqual(report["lost"], lost)
                for field in ("coverage_after", "top3_overlap", "first_same"):
                    self.assertEqual(report[field], 78 - len(lost))
        self.assertEqual(fixed, 42)

    def test_all_intents_pass_coverage_but_fail_first_choice(self):
        first_same = 0
        for name in ("academic", "humanities", "nature"):
            theme = Path("benchmarks/themes") / name
            run = self.replay(theme)
            path = run / "manifest.draft.json"
            draft = json.loads(path.read_bytes())
            for sample in draft["samples"]:
                sample["suitable_for"] = INTENTS
            save(path, draft)
            report = evaluate(run, theme)
            self.assertEqual(report["coverage_after"], 78)
            self.assertEqual(report["top3_overlap"] + len(report["no_overlap"]), 78)
            first_same += report["first_same"]
        self.assertLess(first_same, 116)

    def test_image_review_counts_as_miss_and_fixed_image_as_false_positive(self):
        theme = Path("benchmarks/themes/academic")
        run = self.replay(theme)
        reference = json.loads((theme / "manifest.json").read_bytes())
        reference["template_file"] = "source.pptx"
        fixed = reference["samples"][1]
        del fixed["slots"]["image"]
        fixed["required_image_count"] = 0
        fixed["supported_elements"].remove("image")
        save(run.parent.parent / "manifest.json", reference)
        path = run / "pages/11.json"
        page = json.loads(path.read_bytes())
        analysis = page["analysis"]
        image = next(s for s in analysis["slots"] if s["key"] == "image")
        analysis["slots"].remove(image)
        analysis["review"].append({"ref": image["ref"], "reason": "含原课文字"})
        save(path, page)
        save(run / "plan.json", {"analysis_complete": True, "ready_for_trial": False})
        report = evaluate(run, run.parent.parent)
        self.assertEqual(report["image_hits"], 6)
        self.assertEqual(report["image_false_positives"], [[2, "image"]])
        self.assertEqual(report["image_misses"], [[11, "image"]])
        self.assertEqual(report["image_reviews"], [[11, "image"]])
        self.assertEqual(report["top3_overlap"], 0)
        self.assertEqual(report["first_same"], 0)

    def test_first_choice_body_compression(self):
        theme = Path("benchmarks/themes/academic")
        run = self.replay(theme)
        path = run / "manifest.draft.json"
        draft = json.loads(path.read_bytes())
        draft["samples"][18]["slots"]["body"].update(max_lines=1, line_chars=1)
        save(path, draft)
        report = evaluate(run, theme)
        self.assertEqual(report["coverage_after"], 78)
        self.assertEqual(len(report["compression_risk"]), 4)
        self.assertEqual(report["courses"]["biology"]["compression_risk"], 2)
        self.assertIn({"page": "biology/p09", "slide": 19, "slots": ["body"]}, report["compression_risk"])

    def test_mismatched_source_and_fixed_number_instead_of_body(self):
        theme = Path("benchmarks/themes/academic")
        run = self.replay(theme)
        with self.assertRaisesRegex(ValueError, "原稿"):
            evaluate(run, theme.parent / "nature")
        path = run / "pages/16.json"
        page = json.loads(path.read_bytes())
        slot = next(s for s in page["analysis"]["slots"] if s["key"] == "item1_body")
        serial = next(s for s in page["analysis"]["fixed"] if s["ref"] == "b")
        slot["ref"], serial["ref"] = serial["ref"], slot["ref"]
        save(path, page)
        save(run / "plan.json", {"analysis_complete": True, "ready_for_trial": False})
        report = evaluate(run, theme)
        self.assertEqual(report["hits"], 114)
        self.assertEqual(report["fixed_text_mistakes"], [[16, "序号 46"]])
        self.assertEqual(report["body_order_errors"], [16])
        self.assertEqual(len(report["lost"]), 78)

    def test_key_swaps_and_stale_previews(self):
        theme = Path("benchmarks/themes/academic")
        run = self.replay(theme)
        path = run / "pages/16.json"
        page = json.loads(path.read_bytes())
        a, b = page["analysis"]["slots"][1::4]
        a["ref"], b["ref"] = b["ref"], a["ref"]
        save(path, page)
        self.assertEqual(len(evaluate(run, theme)["slot_key_errors"]), 2)
        previews = run.parent.parent / "previews"
        shutil.copyfile(previews / "01.png", previews / "02.png")
        with self.assertRaisesRegex(ValueError, "预览"):
            evaluate(run, theme)
