import json
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from src.agents.pipeline import run


def offline(prompt, data, previews):
    """仅替代模型调用，选首个候选，按原稿逐字填入，保留全部检查和持久化。"""
    if "pages" in data:
        assert set(previews) == set(data["samples"]) == {s for p in data["pages"] for s in p["candidates"]}
        return {"pages": [
            {"page_id": p["page_id"], "sample_id": p["candidates"][0],
             "selection_reason": "离线测试首个候选", "presentation_strategy": p["teaching_goal"]}
            for p in data["pages"]]}
    page = data["page"]
    values = [v for section in page["sections"] for v in [section["title"], "\n".join(section["points"])]]
    return {"bindings": dict(zip(data["text_slots"], values, strict=True)),
            "assets": dict(zip(data["image_slots"], page["asset_ids"], strict=True)),
            "speaker_notes": "", "overrides": {}}


offline.parameters = {"model": "offline"}


class PipelineTests(unittest.TestCase):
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
