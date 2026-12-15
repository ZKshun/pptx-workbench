import json
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from src.agents.pipeline import run


def offline(prompt, data, previews):
    """仅替代模型调用，选首个候选，按原稿逐字填入，保留全部检查和持久化。"""
    if "pages" in data:
        samples = {s for p in data["pages"] for s in p["candidates"]}
        assets = {a for p in data["pages"] for a in p.get("asset_ids", [])}
        assert set(data["samples"]) == samples
        assert set(data["assets"]) == assets
        assert set(previews) == {f"sample:{s}" for s in samples} | {f"asset:{a}" for a in assets}
        assert all(path.is_file() for path in previews.values())
        for page in data["pages"]:
            if page.get("asset_ids"):
                assert set(page["image_fit"]) == set(page["candidates"])
                for fit in page["image_fit"].values():
                    assert [slot["asset_id"] for slot in fit.values()] == page["asset_ids"]
        return {"pages": [
            {"page_id": p["page_id"], "sample_id": p["candidates"][0],
             "selection_reason": "离线测试首个候选", "presentation_strategy": p["teaching_goal"]}
            for p in data["pages"]]}
    page = data["page"]
    assert list(previews) == ["sample:" + data["design"]["sample_id"]]
    assert all(slot["visual_role"] and slot["content_guidance"] and slot["font_size"]
               for slot in data["text_slots"].values())
    values = [v for section in page["sections"] for v in [section["title"], "\n".join(section["points"])]]
    return {"bindings": dict(zip(data["text_slots"], values, strict=True)),
            "assets": dict(zip(data["image_slots"], page["asset_ids"], strict=True)),
            "speaker_notes": "", "overrides": {}}


offline.parameters = {"model": "offline"}


class PipelineTests(unittest.TestCase):
    @patch("src.agents.pipeline.datetime")
    def test_same_timestamp_keeps_both_runs(self, clock):
        clock.now.return_value.strftime.return_value = "20261215T000000000000Z"
        with TemporaryDirectory() as tmp:
            paths = [run(Path("benchmarks/lessons/physics"), Path("benchmarks/themes/academic"),
                         Path(tmp), offline) for _ in range(2)]
            self.assertNotEqual(paths[0], paths[1])
            for folder in paths:
                self.assertEqual(json.loads((folder / "model.json").read_bytes())["run_id"], folder.name)

    def test_all_combinations(self):
        lessons = {"physics": 20, "mathematics": 18, "biology": 22, "chinese": 18}
        themes = sorted(path.name for path in Path("benchmarks/themes").iterdir() if path.is_dir())
        with TemporaryDirectory() as tmp, closing(sqlite3.connect(Path(tmp) / "workbench.db")) as db:
            for name, count in lessons.items():
                for theme in themes:
                    with self.subTest(lesson=name, theme=theme):
                        folder = run(Path("benchmarks/lessons") / name, Path("benchmarks/themes") / theme,
                                     Path(tmp), offline)
                        row = db.execute("SELECT metadata, content, manifest, design, production FROM runs "
                                         "WHERE run_id = ?", (folder.name,)).fetchone()
                        keys = ["model", "content", "manifest", "design", "production"]
                        self.assertEqual({p.stem for p in folder.glob("*.json")}, set(keys))
                        for key, value in zip(keys, row, strict=True):
                            self.assertEqual(json.loads(value), json.loads((folder / f"{key}.json").read_bytes()))
                        meta, content, manifest, plan, output = map(json.loads, row)
                        self.assertEqual(meta["parameters"]["model"], "offline")
                        self.assertEqual(len(output["pages"]), count)
                        for page, choice, result in zip(content["pages"], plan["pages"], output["pages"], strict=True):
                            self.assertEqual(result["page_id"], page["page_id"])
                            self.assertEqual(result["sample_id"], choice["sample_id"])
                            self.assertEqual(result["theme_id"], theme)
                            self.assertEqual(result["theme_version"], manifest["version"])
                            self.assertEqual(result["based_on_content_revision"], page["revision"])
                            self.assertEqual(result["bindings"]["title"], page["title"])
                            self.assertEqual(result["bindings"].get("table"), page.get("table"))
                            self.assertEqual(list(result["assets"].values()), page.get("asset_ids", []))
                            self.assertEqual(result["speaker_notes"], page["speaker_notes"])
            self.assertEqual(db.execute("SELECT count(*) FROM runs").fetchone()[0], len(lessons) * len(themes))
