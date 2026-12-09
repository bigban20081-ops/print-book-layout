#!/usr/bin/env python3
"""Copy the Typst starter and working review forms into a new book project."""

import argparse
from pathlib import Path
import shutil
import sys


def main():
    parser = argparse.ArgumentParser(description="Скопировать Typst-шаблон и формы приёмки в новый каталог.")
    parser.add_argument("project", type=Path, help="новый каталог книги")
    target = parser.parse_args().project
    assets = Path(__file__).resolve().parent.parent / "assets"
    try:
        target.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        print(f"Каталог проекта уже существует: {target}", file=sys.stderr)
        return 1
    except OSError as error:
        print(f"Не удалось создать каталог проекта: {error}", file=sys.stderr)
        return 1

    try:
        shutil.copytree(assets / "typst-starter", target, dirs_exist_ok=True)
        review = target / "review"
        review.mkdir()
        for form in (
            "print-brief.md",
            "chapter-editorial-checklist.md",
            "fact-check.md",
            "visual-brief.md",
            "character-reference.md",
            "illustration-register.md",
            "review-sheet.md",
            "pdf-acceptance.md",
        ):
            shutil.copyfile(assets / form, review / form)
    except OSError as error:
        print(f"Не удалось закончить копирование шаблона: {error}", file=sys.stderr)
        return 1
    print(f"Проект создан: {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
