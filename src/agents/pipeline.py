from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from src.agents.page_designer.agent import design
from src.agents.page_producer.agent import produce
from src.schemas import Lesson, Manifest
from src.storage.repository import save
from src.tools.templates import validate_inputs


def fingerprint(folder: Path, suffixes):
    digest = sha256()
    for path in sorted(folder.rglob("*")):
        if path.suffix in suffixes:
            digest.update(path.relative_to(folder).as_posix().encode())
            data = path.read_bytes()
            if path.suffix in {".json", ".md", ".py"}:
                data = data.replace(b"\r\n", b"\n")
            digest.update(sha256(data).digest())
    return digest.hexdigest()


def run(lesson_dir: Path, theme_dir: Path, output: Path, complete) -> Path:
    """整课规划后逐页制作，仅保存通过结构与引用检查的完整稿。"""
    lesson = Lesson.model_validate_json((lesson_dir / "content.json").read_bytes())
    manifest = Manifest.model_validate_json((theme_dir / "manifest.json").read_bytes())
    validate_inputs(lesson, manifest, lesson_dir, theme_dir)
    files = {".json", ".jpg", ".png", ".pptx"}
    metadata = {
        "run_id": datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + "-" + uuid4().hex[:8],
        "lesson_id": lesson.lesson_id, "lesson_version": lesson.version,
        "theme_id": manifest.theme_id, "theme_version": manifest.version,
        "lesson_sha256": fingerprint(lesson_dir, files), "theme_sha256": fingerprint(theme_dir, files),
        "agent_sha256": fingerprint(Path(__file__).parents[1], {".py", ".md"}),
        "parameters": complete.parameters,
    }
    plan = design(lesson, manifest, theme_dir, lesson_dir, complete)
    samples = {s.sample_id: s for s in manifest.samples}
    pages = []
    for page, choice in zip(lesson.pages, plan.pages, strict=True):
        try:
            pages.append(produce(lesson, page, choice, manifest, samples[choice.sample_id], theme_dir, complete))
        except ValueError as exc:
            raise ValueError(f"{page.page_id} 制作失败，{exc}") from exc
    return save(output, metadata, lesson, manifest, plan, pages)
