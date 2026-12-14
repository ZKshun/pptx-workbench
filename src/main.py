import argparse
from pathlib import Path

from src.llm.client import DeepSeek
from src.pipeline import run


def main():
    parser = argparse.ArgumentParser(description="根据课程与主题生成页面制作稿")
    for name in ("lesson", "theme"):
        root = Path("benchmarks") / (name + "s")
        parser.add_argument("--" + name, required=True,
                            choices=sorted(d.name for d in root.iterdir() if d.is_dir()))
    args = parser.parse_args()
    folder = run(Path("benchmarks/lessons") / args.lesson, Path("benchmarks/themes") / args.theme,
                 Path("outputs"), DeepSeek())
    print(folder / "production.json")


if __name__ == "__main__":
    main()
