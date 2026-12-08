#!/usr/bin/env python3
"""Build a Typst book and inspect the resulting PDF with Poppler."""

import argparse
from dataclasses import asdict, dataclass, field
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys


TRIM_TOLERANCE_MM = 0.1
RENDER_DPI = 120
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PNG_END = b"\x00\x00\x00\x00IEND\xae\x42\x60\x82"


class CheckError(Exception):
    """A tool failed or its output could not be verified."""


@dataclass
class Check:
    status: str
    summary: str
    details: dict = field(default_factory=dict)


def positive_number(value):
    try:
        number = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError("ожидается положительное число") from None
    if not math.isfinite(number) or number <= 0:
        raise argparse.ArgumentTypeError("ожидается конечное положительное число")
    return number


def positive_int(value):
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("ожидается целое положительное число") from None
    if number <= 0:
        raise argparse.ArgumentTypeError("ожидается целое положительное число")
    return number


def font_prefix(value):
    if not value or any(character.isspace() for character in value):
        raise argparse.ArgumentTypeError("укажи префикс PostScript-имени без пробелов")
    return value


def parse_arguments():
    parser = argparse.ArgumentParser(description="Собрать книгу Typst и проверить итоговый PDF.")
    parser.add_argument("source", type=Path, help="входной файл book.typ")
    parser.add_argument("--output-dir", required=True, type=Path, help="новый каталог результатов")
    parser.add_argument(
        "--trim-mm", required=True, nargs=2, type=positive_number, metavar=("WIDTH", "HEIGHT"),
        help=f"обрезной формат в мм, допуск ±{TRIM_TOLERANCE_MM} мм по каждой оси",
    )
    parser.add_argument("--expected-pages", type=positive_int, help="ожидаемое число страниц PDF")
    parser.add_argument(
        "--font-prefix", action="append", default=[], type=font_prefix,
        help="разрешённый префикс PostScript-имени, можно указать несколько раз",
    )
    parser.add_argument("--min-ppi", type=positive_int, help="минимальный эффективный PPI по обеим осям растра")
    return parser.parse_args()


def run(*arguments, cwd=None):
    tool = arguments[0]
    try:
        result = subprocess.run(
            arguments, cwd=cwd, env={**os.environ, "LC_ALL": "C"},
            capture_output=True, encoding="utf-8", errors="replace", check=False,
        )
    except FileNotFoundError:
        raise CheckError(f"Команда {tool} не найдена в PATH. Проверь установку программ.") from None
    if result.returncode:
        error = "\n".join(output.strip() for output in (result.stderr, result.stdout) if output.strip())
        raise CheckError(f"{tool} завершился с кодом {result.returncode}.\n{error}".strip())
    return result


def compile_book(source, pdf):
    if not source.is_file() or source.suffix.lower() != ".typ":
        raise CheckError(f"Входной файл .typ не найден: {source}")
    version = run("typst", "--version").stdout.strip()
    result = run("typst", "compile", "--root", str(source.parent), str(source), str(pdf), cwd=source.parent)
    diagnostics = "\n".join(output.strip() for output in (result.stdout, result.stderr) if output.strip())
    return Check("pass", f"{version} собрал book.pdf.", {"version": version, "diagnostics": diagnostics})


def read_pdf(pdf):
    info = run("pdfinfo", str(pdf)).stdout
    pages = re.search(r"^Pages:\s*(\d+)\s*$", info, re.MULTILINE)
    version = re.search(r"^PDF version:\s*(\S+)", info, re.MULTILINE)
    if not pages or int(pages[1]) < 1:
        raise CheckError("pdfinfo не подтвердил наличие страниц в book.pdf.")
    digest = hashlib.sha256()
    with pdf.open("rb") as stream:
        for data in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(data)
    poppler_version = None
    try:
        version_output = run("pdfinfo", "-v")
    except (CheckError, OSError):
        pass
    else:
        version_lines = (version_output.stdout.strip() or version_output.stderr.strip()).splitlines()
        if version_lines:
            poppler_version = version_lines[0]
    return Check(
        "pass", f"PDF читается, страниц: {pages[1]}.",
        {"pages": int(pages[1]), "pdf_version": version[1] if version else None,
         "sha256": digest.hexdigest(), "poppler_version": poppler_version},
    )


def check_page_count(actual, expected):
    details = {"actual": actual, "expected": expected}
    if expected is None:
        return Check("skipped", f"Ожидаемое число не задано. В PDF {actual} стр.", details)
    status = "pass" if actual == expected else "fail"
    return Check(status, f"Ожидалось {expected} стр., получено {actual}.", details)


def check_trim(pdf, pages, expected):
    info = run("pdfinfo", "-f", "1", "-l", str(pages), "-box", str(pdf)).stdout
    rotations = {
        int(page): int(angle) % 360
        for page, angle in re.findall(r"^Page\s+(\d+)\s+rot:\s*(-?\d+)\s*$", info, re.MULTILINE)
    }
    boxes = {
        int(page): list(map(float, coords.split()))
        for page, coords in re.findall(r"^Page\s+(\d+)\s+TrimBox:\s*([-+.\d\t ]+)$", info, re.MULTILINE)
    }
    observed = []
    incorrect = []
    for page in range(1, pages + 1):
        box = boxes.get(page, [])
        rotation = rotations.get(page)
        if len(box) != 4 or rotation not in (0, 90, 180, 270):
            raise CheckError(f"Не удалось определить эффективный TrimBox или поворот страницы {page}.")
        x1, y1, x2, y2 = box
        dimensions = [(x2 - x1) * 25.4 / 72, (y2 - y1) * 25.4 / 72]
        if rotation in (90, 270):
            dimensions.reverse()
        observed.append({"page": page, "mm": [round(mm, 3) for mm in dimensions], "rotation": rotation})
        if any(actual <= 0 or abs(actual - target) > TRIM_TOLERANCE_MM for actual, target in zip(dimensions, expected)):
            incorrect.append(page)
    summary = f"Эффективный TrimBox {expected[0]:g} × {expected[1]:g} мм, допуск ±{TRIM_TOLERANCE_MM} мм."
    if incorrect:
        mismatches = ", ".join(
            f'{item["page"]} ({item["mm"][0]:g} × {item["mm"][1]:g} мм)'
            for item in observed if item["page"] in incorrect[:10]
        )
        summary += f" Расхождение на страницах {mismatches}."
        if len(incorrect) > 10:
            summary += f" Всего расхождений: {len(incorrect)}."
    return Check(
        "fail" if incorrect else "pass", summary,
        {"expected_mm": expected, "tolerance_mm": TRIM_TOLERANCE_MM, "pages": observed, "mismatches": incorrect},
    )


def table_rows(output, columns, tool):
    lines = output.splitlines()
    if len(lines) < 2 or lines[0].split()[:len(columns)] != columns or not lines[1].startswith("---"):
        raise CheckError(f"Не распознаны заголовки таблицы {tool}.")
    return [line.split() for line in lines[2:] if line.strip()]


def check_fonts(pdf, prefixes):
    rows = table_rows(run("pdffonts", str(pdf)).stdout, ["name", "type", "encoding", "emb"], "pdffonts")
    fonts = []
    for row in rows:
        if len(row) < 8 or row[-5] not in ("yes", "no"):
            raise CheckError(f"Не распознана строка pdffonts: {' '.join(row)}")
        postscript_name = re.sub(r"^[A-Z]{6}\+", "", row[0])
        allowed = not prefixes or postscript_name.startswith(tuple(prefixes))
        fonts.append({"name": postscript_name, "embedded": row[-5] == "yes", "allowed": allowed})
    details = {"prefixes": prefixes, "fonts": fonts}
    if not fonts:
        if prefixes:
            return Check("fail", "В PDF нет шрифтов, хотя указан ожидаемый префикс.", details)
        return Check("skipped", "В PDF нет шрифтов для проверки.", details)
    unembedded = sorted({font["name"] for font in fonts if not font["embedded"]})
    unexpected = sorted({font["name"] for font in fonts if not font["allowed"]})
    summary = "Фактические шрифты: " + ", ".join(sorted({font["name"] for font in fonts})) + "."
    if unembedded:
        summary += " Не встроены: " + ", ".join(unembedded) + "."
    if unexpected:
        summary += " Вне списка разрешённых: " + ", ".join(unexpected) + "."
    return Check("fail" if unembedded or unexpected else "pass", summary, details)


def inventory_rasters(pdf):
    rows = table_rows(run("pdfimages", "-list", str(pdf)).stdout, ["page", "num", "type"], "pdfimages")
    images = []
    for row in rows:
        if len(row) < 15 or row[2] not in ("image", "mask", "smask", "stencil"):
            raise CheckError(f"Не распознана строка pdfimages: {' '.join(row)}")
        if row[2] != "image":
            continue
        try:
            resolution = [int(value) for value in row[-4:-2]]
            images.append({"page": int(row[0]), "number": int(row[1]), "ppi": resolution})
        except ValueError:
            raise CheckError(f"Не удалось прочитать PPI растра: {' '.join(row)}") from None
    return Check("pass", f"Растровых изображений: {len(images)}. Вспомогательные маски исключены.", {"images": images})


def check_resolution(images, minimum):
    observed = min((min(image["ppi"]) for image in images), default=None)
    details = {"minimum_ppi": minimum, "observed": observed}
    if minimum is None or not images:
        reason = "Порог PPI не задан." if minimum is None else "В PDF нет растровых изображений."
        return Check("skipped", reason, details)
    below_minimum = [image for image in images if min(image["ppi"]) < minimum]
    summary = f"Минимум по обеим осям: {observed} PPI при пороге {minimum} PPI."
    if below_minimum:
        pages = ", ".join(map(str, sorted({image["page"] for image in below_minimum})))
        summary += f" Ниже порога на страницах {pages}."
    return Check("fail" if below_minimum else "pass", summary, {**details, "below_minimum": below_minimum})


def is_png(path):
    if path.stat().st_size < 45:
        return False
    with path.open("rb") as stream:
        header = stream.read(16)
        stream.seek(-12, os.SEEK_END)
        return header == PNG_SIGNATURE + b"\x00\x00\x00\x0dIHDR" and stream.read(12) == PNG_END


def render_pages(pdf, output, page_count):
    directory = output / "pages"
    directory.mkdir()
    run("pdftoppm", "-r", str(RENDER_DPI), "-png", "-forcenum", str(pdf), str(directory / "page"))
    renders = sorted(directory.glob("page-*.png"))
    numbers = []
    invalid = []
    for path in renders:
        match = re.fullmatch(r"page-(\d+)\.png", path.name)
        if not match or not is_png(path):
            invalid.append(path.name)
        else:
            numbers.append(int(match[1]))
    if invalid or sorted(numbers) != list(range(1, page_count + 1)):
        return Check("fail", f"Набор рендеров неполный или повреждён. Получено {len(numbers)} из {page_count}.",
                     {"valid_pages": numbers, "invalid_files": invalid})
    return Check("pass", f"Получено {len(renders)} PNG из итогового PDF, {RENDER_DPI} DPI.",
                 {"directory": directory.name, "dpi": RENDER_DPI, "count": len(renders)})


def record(checks, key, inspect, *arguments):
    try:
        checks[key] = inspect(*arguments)
    except (CheckError, OSError) as error:
        checks[key] = Check("fail", str(error))
    return checks[key]


def inspect_book(checks, args, source, pdf):
    if record(checks, "compile", compile_book, source, pdf).status != "pass":
        return
    pdf_info = record(checks, "pdf", read_pdf, pdf)
    if pdf_info.status != "pass":
        return
    pages = pdf_info.details["pages"]
    record(checks, "page_count", check_page_count, pages, args.expected_pages)
    record(checks, "trim", check_trim, pdf, pages, args.trim_mm)
    record(checks, "fonts", check_fonts, pdf, args.font_prefix)
    raster = record(checks, "raster_inventory", inventory_rasters, pdf)
    if raster.status == "pass":
        record(checks, "image_resolution", check_resolution, raster.details["images"], args.min_ppi)
    record(checks, "renders", render_pages, pdf, pdf.parent, pages)


def write_reports(output, report, labels):
    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = ["# Отчёт по сборке книги", "", f"Автоматические проверки — **{report['status']}**.", ""]
    if report["pdf_sha256"]:
        lines += [f"PDF — `book.pdf`", f"SHA-256 — `{report['pdf_sha256']}`", ""]
    lines += ["| Проверка | Статус | Результат |", "| --- | --- | --- |"]
    diagnostics = report["checks"]["compile"]["details"].get("diagnostics")
    for key, check in report["checks"].items():
        summary = " ".join(check["summary"].splitlines()).replace("|", "\\|")
        lines.append(f"| {labels[key]} | {check['status']} | {summary} |")
    if diagnostics:
        lines += ["", "## Диагностика Typst", "", *("    " + line for line in diagnostics.splitlines())]
    lines += ["", "Фактические измерения по страницам и ресурсам сохранены в [report.json](report.json)."]
    (output / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    args = parse_arguments()
    output = args.output_dir.absolute()
    try:
        output.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        print(f"Каталог результата уже существует: {output}. Укажи новый каталог.", file=sys.stderr)
        return 1
    except OSError as error:
        print(f"Не удалось создать каталог отчёта: {error}", file=sys.stderr)
        return 1
    labels = {
        "compile": "Сборка Typst",
        "pdf": "Чтение PDF",
        "page_count": "Количество страниц",
        "trim": "Обрезной формат",
        "fonts": "Шрифты",
        "raster_inventory": "Растры",
        "image_resolution": "Разрешение растров",
        "renders": "Рендеры страниц",
        "visual_review": "Визуальная приёмка",
        "pdf_x": "PDF/X и параметры типографии",
    }
    checks = {key: Check("skipped", "Пропущено после ошибки предыдущего этапа.") for key in labels}
    checks["visual_review"] = Check("skipped", "Просмотри готовый PDF и развороты вручную.")
    checks["pdf_x"] = Check("skipped", "Для приёмки по ТЗ используй согласованный с типографией валидатор.")
    source = args.source.absolute()
    try:
        source = source.resolve()
    except (OSError, RuntimeError) as error:
        checks["compile"] = Check("fail", f"Не удалось определить путь к исходнику: {error}")
    else:
        inspect_book(checks, args, source, output / "book.pdf")
    status = "fail" if any(check.status == "fail" for check in checks.values()) else "pass"
    report = {
        "status": status, "source": str(source), "command": [sys.executable, *sys.argv],
        "pdf_sha256": checks["pdf"].details.get("sha256"),
        "checks": {key: asdict(check) for key, check in checks.items()},
    }
    try:
        write_reports(output, report, labels)
    except OSError as error:
        print(f"Не удалось записать отчёт: {error}", file=sys.stderr)
        return 1
    destination = sys.stderr if status == "fail" else sys.stdout
    print(f"{status}: {output / 'report.md'}", file=destination)
    return int(status == "fail")


if __name__ == "__main__":
    sys.exit(main())
