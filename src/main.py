import argparse
import os
from pathlib import Path

from src.agents.pipeline import run
from src.llm.deepseek_flash import DeepSeekFlash


def main():
    parser = argparse.ArgumentParser(description="根据课程与主题生成页面制作稿")
    for name in ("lesson", "theme"):
        root = Path("benchmarks") / (name + "s")
        parser.add_argument("--" + name, required=True,
                            choices=sorted(d.name for d in root.iterdir() if d.is_dir()))
    args = parser.parse_args()
    models = {DeepSeekFlash.name: DeepSeekFlash}
    model = os.getenv("DEEPSEEK_MODEL", DeepSeekFlash.name)
    if model not in models:
        parser.error(f"未接入模型 {model}，可用模型为 {', '.join(models)}")
    folder = run(Path("benchmarks/lessons") / args.lesson, Path("benchmarks/themes") / args.theme,
                 Path("outputs"), models[model]())
    print(folder / "production.json")


if __name__ == "__main__":
    main()
