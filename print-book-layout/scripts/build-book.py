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
import tempfile
from urllib.parse import quote

if __name__ == "__main__" and sys.version_info < (3, 10):
    raise SystemExit("Для сборки нужен Python 3.10 или новее. Проверь версию командой python3 --version.")

from blank_pages import BlankPageCheckError, find_blank_pages
from book_manifest import (
    DEFAULT_GEOMETRY_TOLERANCE_MM,
    ManifestError,
    load_manifest,
    read_review_pdf_sha256,
    verify_chapters,
    verify_dependencies,
    verify_files,
)
from chapter_text import ChapterTextError, compare_chapter_text
from cover_link import CoverLinkError, check_cover_link
from print_geometry import PrintGeometryError, print_geometry_check, read_page_boxes, trim_check
from safe_margins import SafeMarginsError, check_safe_margins
from spread_review import SpreadReviewError, write_spread_review
from toc_review import TocReviewError, check_toc


PDF_LAYOUT_CHECKS = {
    "blank_pages": "проверкой пустых страниц",
    "chapter_text": "сверкой текста глав",
    "trim": "проверкой обрезного формата",
    "print_geometry": "проверкой геометрии по ТЗ типографии",
    "safe_margins": "проверкой безопасных полей",
    "toc": "сверкой оглавления",
    "cover_link": "сверкой обложки с блоком",
}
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
    parser.add_argument("source", nargs="?", type=Path, help="входной файл book.typ для пробной сборки")
    parser.add_argument("--manifest", type=Path, help="манифест утверждённых входов и настроек сборки")
    parser.add_argument("--output-dir", required=True, type=Path, help="новый каталог результатов")
    parser.add_argument(
        "--trim-mm", nargs=2, type=positive_number, metavar=("WIDTH", "HEIGHT"),
        help=f"обрезной формат в мм, допуск ±{DEFAULT_GEOMETRY_TOLERANCE_MM} мм по каждой оси",
    )
    parser.add_argument("--expected-pages", type=positive_int, help="ожидаемое число страниц PDF")
    parser.add_argument(
        "--font-prefix", action="append", default=[], type=font_prefix,
        help="разрешённый префикс PostScript-имени, можно указать несколько раз",
    )
    parser.add_argument("--min-ppi", type=positive_int, help="минимальный эффективный PPI по обеим осям растра")
    parser.add_argument("--compare-pdf", type=Path, help="предыдущий PDF для сравнения разворотов")
    parser.add_argument("--interior-report", type=Path, help="отчёт сборки блока для проверки обложки")
    args = parser.parse_args()
    if args.manifest is not None:
        if args.source is not None or any((args.trim_mm, args.expected_pages, args.font_prefix, args.min_ppi)):
            parser.error("с --manifest не указывай файл .typ и параметры проверки: они заданы в манифесте")
    elif args.source is None or args.trim_mm is None:
        parser.error("укажи --manifest или файл .typ и --trim-mm для пробной сборки")
    if args.interior_report is not None and args.manifest is None:
        parser.error("--interior-report используется с манифестом обложки")
    return args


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


def compile_book(source, pdf, root=None, deps_path=None):
    if not source.is_file() or source.suffix.lower() != ".typ":
        raise CheckError(f"Входной файл .typ не найден: {source}")
    if root is None:
        root = source.parent
    arguments = ["typst", "compile", "--root", str(root)]
    if deps_path is not None:
        arguments.extend(("--deps", str(deps_path), "--deps-format", "json"))
    version = run("typst", "--version").stdout.strip()
    result = run(*arguments, str(source), str(pdf), cwd=root)
    diagnostics = "\n".join(output.strip() for output in (result.stdout, result.stderr) if output.strip())
    return Check("pass", f"{version} собрал book.pdf.", {"version": version, "diagnostics": diagnostics})


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for data in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(data)
    return digest.hexdigest()


def read_pdf(pdf):
    info = run("pdfinfo", str(pdf)).stdout
    pages = re.search(r"^Pages:\s*(\d+)\s*$", info, re.MULTILINE)
    version = re.search(r"^PDF version:\s*(\S+)", info, re.MULTILINE)
    if not pages or int(pages[1]) < 1:
        raise CheckError("pdfinfo не подтвердил наличие страниц в book.pdf.")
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
         "sha256": sha256(pdf), "poppler_version": poppler_version},
    )


def check_page_count(actual, expected):
    details = {"actual": actual, "expected": expected}
    if expected is None:
        return Check("skipped", f"Ожидаемое число не задано. В PDF {actual} стр.", details)
    status = "pass" if actual == expected else "fail"
    return Check(status, f"Ожидалось {expected} стр., получено {actual}.", details)


def inspect_page_geometry(checks, pdf, pages, trim_mm, print_spec):
    if print_spec is None or not print_spec.safe_mm:
        checks["safe_margins"] = Check("skipped", "Безопасные поля в ТЗ не заданы.")
    try:
        info = run("pdfinfo", "-f", "1", "-l", str(pages), "-box", str(pdf)).stdout
        page_boxes = read_page_boxes(info, pages)
    except (CheckError, PrintGeometryError, OSError) as error:
        summary = f"Не удалось прочитать рамки PDF. {error}"
        checks["trim"] = Check("fail", summary)
        if print_spec is not None:
            checks["print_geometry"] = Check("fail", summary, {"source": print_spec.source})
            if print_spec.safe_mm:
                checks["safe_margins"] = Check("fail", summary)
        return

    tolerance = print_spec.tolerance_mm if print_spec is not None else DEFAULT_GEOMETRY_TOLERANCE_MM
    record(checks, "trim", lambda: Check(*trim_check(page_boxes, trim_mm, tolerance)))
    if print_spec is not None:
        record(checks, "print_geometry", lambda: Check(*print_geometry_check(page_boxes, print_spec)))
        if print_spec.safe_mm:
            record(checks, "safe_margins", inspect_safe_margins, pdf, page_boxes, print_spec)


def inspect_safe_margins(pdf, page_boxes, spec):
    bbox = run("pdftotext", "-bbox", "-enc", "UTF-8", str(pdf), "-").stdout
    return Check(*check_safe_margins(bbox, page_boxes, spec))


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


def build_spread_review(output, page_count, binding, previous_pdf):
    previous_count = None
    previous_details = {}
    if previous_pdf is not None:
        previous_pdf = previous_pdf.absolute()
        previous = read_pdf(previous_pdf).details
        previous_count = previous["pages"]
        previous_directory = output / "previous"
        previous_directory.mkdir()
        rendered = render_pages(previous_pdf, previous_directory, previous_count)
        if rendered.status == "fail":
            raise CheckError(f"Не удалось подготовить предыдущий PDF. {rendered.summary}")
        if sha256(previous_pdf) != previous["sha256"]:
            raise CheckError("Предыдущий PDF изменился при рендере. Запусти сравнение заново.")
        previous_details = {"previous_pdf": str(previous_pdf), "previous_sha256": previous["sha256"]}
    details = write_spread_review(output, page_count, previous_count, binding)
    summary = f"Готов обзор разворотов. Текущих разворотов: {details['spreads']}."
    if previous_count is not None:
        summary += f" Изменилось при сравнении: {len(details['changed_spreads'])}."
    return Check("pass", summary, {**details, **previous_details})


def check_blank_pages(pdf, page_count):
    pages = find_blank_pages(pdf, page_count)
    details = {"pages": pages, "checked_pages": page_count}
    if pages:
        numbers = ", ".join(map(str, pages))
        return Check("fail", f"Пустые полосы или полосы только с фолио. Физические страницы PDF — {numbers}.", details)
    return Check("pass", f"Пустых страниц нет. Проверено {page_count} стр. PDF.", details)


def record(checks, key, inspect, *arguments):
    try:
        checks[key] = inspect(*arguments)
    except (BlankPageCheckError, ChapterTextError, CheckError, CoverLinkError, ManifestError,
            PrintGeometryError, SafeMarginsError, SpreadReviewError, TocReviewError, OSError) as error:
        checks[key] = Check("fail", str(error))
    return checks[key]


def inspect_pdf(checks, pdf, trim_mm, expected_pages, font_prefixes, min_ppi, print_spec=None):
    pdf_info = record(checks, "pdf", read_pdf, pdf)
    if pdf_info.status != "pass":
        return
    pages = pdf_info.details["pages"]
    record(checks, "page_count", check_page_count, pages, expected_pages)
    inspect_page_geometry(checks, pdf, pages, trim_mm, print_spec)
    record(checks, "fonts", check_fonts, pdf, font_prefixes)
    raster = record(checks, "raster_inventory", inventory_rasters, pdf)
    if raster.status == "pass":
        record(checks, "image_resolution", check_resolution, raster.details["images"], min_ppi)
    record(checks, "blank_pages", check_blank_pages, pdf, pages)
    record(checks, "renders", render_pages, pdf, pdf.parent, pages)


def check_approved_files(manifest):
    details = verify_files(manifest)
    return Check("pass", f"Версии и SHA-256 подтверждены для {len(manifest.files)} файлов.", details)


def check_actual_dependencies(manifest, dependencies):
    details = verify_dependencies(manifest, dependencies, manifest.root)
    return Check("pass", "Фактические входы Typst совпали с перечнем файлов для компиляции.", details)


def check_chapter_order(manifest):
    query = "query(<book-chapter>).map(item => item.value)"
    if manifest.chapter_text:
        query = "query(<book-chapter>).map(item => (chapter: item.value, page: item.location().page()))"
    if manifest.toc is not None:
        query = """query(<book-chapter>).map(item => {
          let loc = item.location()
          let nums = counter(page).at(loc)
          let pattern = loc.page-numbering()
          let folio = if pattern == none { str(nums.first()) } else { numbering(pattern, ..nums) }
          (chapter: item.value, page: loc.page(), folio: folio)
        })"""
    result = run("typst", "eval", "--root", str(manifest.root), "--in", str(manifest.entry),
                 query, cwd=manifest.root)
    try:
        observed = json.loads(result.stdout)
    except json.JSONDecodeError:
        raise CheckError("Typst не вернул читаемый список меток <book-chapter>.") from None
    if manifest.chapter_text or manifest.toc is not None:
        required = {"chapter", "page", "folio"} if manifest.toc is not None else {"chapter", "page"}
        if not isinstance(observed, list) or any(
            not isinstance(item, dict) or set(item) != required for item in observed
        ):
            raise CheckError("Typst не вернул пути и физические страницы меток <book-chapter>.")
        details = verify_chapters(manifest, [item["chapter"] for item in observed])
        starts = [item["page"] for item in observed]
        if any(type(page) is not int or page < 1 for page in starts):
            raise CheckError("Typst вернул неверные физические страницы меток <book-chapter>.")
        details["starts"] = starts
        if manifest.toc is not None:
            details["toc_targets"] = observed
    else:
        details = verify_chapters(manifest, observed)
    return Check("pass", f"Подтверждён порядок глав по меткам Typst. Глав: {len(manifest.chapters)}.", details)


def check_chapter_text(pdf, manifest, starts, page_count):
    def extract_text(mode):
        modes = {"default": (), "layout": ("-layout",), "raw": ("-raw",)}
        return run("pdftotext", "-enc", "UTF-8", *modes[mode], str(pdf), "-").stdout

    return Check(*compare_chapter_text(manifest, starts, page_count, extract_text))


def inspect_toc(pdf, spec, targets, page_count):
    def read_text(page):
        return run("pdftotext", "-layout", "-enc", "UTF-8", "-f", str(page), "-l", str(page), str(pdf), "-").stdout

    def read_links():
        return run("pdftohtml", "-q", "-xml", "-i", "-zoom", "1", "-f", str(spec.pages[0]),
                   "-l", str(spec.pages[-1]), "-stdout", str(pdf)).stdout

    return Check(*check_toc(spec, targets, page_count, read_text, read_links))


def inspect_cover_link(pdf, manifest, interior_report, pages):
    if pages != 1:
        return Check("fail", f"Ожидалась одностраничная развёртка обложки. В PDF страниц: {pages}.")
    if interior_report is None:
        return Check("fail", "Для cover_for укажи --interior-report с отчётом финального блока.")
    if interior_report.absolute().parent.resolve() == pdf.parent.resolve():
        return Check("fail", "Для обложки нужен отдельный отчёт ранее собранного блока.")
    return Check(*check_cover_link(manifest.cover_for, manifest.trim_mm, manifest.print_spec.tolerance_mm,
                                  interior_report.absolute(), lambda interior_pdf: read_pdf(interior_pdf).details))


def check_unchanged_inputs(manifest, identity):
    if sha256(Path(identity["path"])) != identity["sha256"]:
        raise CheckError("Манифест изменился во время сборки. Запусти сборку заново.")
    details = verify_files(manifest)
    return Check("pass", "Манифест и версии файлов сохранили SHA-256 после сборки и проверки порядка.", details)


def compile_approved_book(checks, manifest, identity, pdf):
    if record(checks, "files_before", check_approved_files, manifest).status != "pass":
        return False
    try:
        with tempfile.TemporaryDirectory(prefix=".locked-", dir=pdf.parent) as directory:
            candidate = Path(directory) / "book.pdf"
            dependencies = Path(directory) / "dependencies.json"
            if record(checks, "compile", compile_book,
                      manifest.entry, candidate, manifest.root, dependencies).status != "pass":
                return False
            if record(checks, "dependencies", check_actual_dependencies, manifest, dependencies).status != "pass":
                return False
            if record(checks, "chapter_order", check_chapter_order, manifest).status != "pass":
                return False
            if record(checks, "files_after", check_unchanged_inputs, manifest, identity).status != "pass":
                return False
            candidate.replace(pdf)
    except OSError as error:
        checks["compile"] = Check("fail", f"Не удалось сохранить подтверждённый PDF: {error}")
        return False
    return True


def bind_pdf_review(root, review, actual_sha256):
    review["actual_sha256"] = actual_sha256
    try:
        if actual_sha256 is None:
            raise ManifestError("PDF недоступен. Сверить SHA-256 не удалось.")
        expected = read_review_pdf_sha256(root, review["path"])
        review["expected_sha256"] = expected
        if expected != actual_sha256:
            raise ManifestError(
                f"SHA-256 не совпадает. В листе указан {expected}, у собранного PDF {actual_sha256}."
            )
    except ManifestError as error:
        review.update(status="fail", declared_status="pass", diagnostic=str(error))


def check_pdf_acceptance(reviews, layout_diagnostic):
    applicable = [review for review in reviews
                  if review.get("scope") == "pdf" and review["status"] != "not_applicable"]
    errors = [f"{review['name']}: {review['diagnostic']}" for review in applicable if review["status"] == "fail"]
    if errors:
        return Check("fail", "\n".join(errors))
    if layout_diagnostic:
        return Check("fail", layout_diagnostic)
    if not applicable:
        return Check("skipped", "Решения по приёмке PDF не заданы.")
    if any(review["status"] == "pending" for review in applicable):
        return Check("skipped", "Есть открытые решения по приёмке PDF.")
    return Check("pass", f"SHA-256 собранного PDF совпал с листами приёмки. Проверено решений: {len(applicable)}.")


def inspect_with_manifest(checks, path, pdf, interior_report=None):
    identity = {"path": str(path.absolute()), "sha256": None}
    try:
        identity["sha256"] = sha256(path)
        manifest = load_manifest(path)
        if sha256(path) != identity["sha256"]:
            raise CheckError("Манифест изменился при чтении. Запусти сборку заново.")
    except (ManifestError, CheckError, OSError, RuntimeError) as error:
        checks["manifest"] = Check("fail", str(error))
        return None, identity, []
    checks["manifest"] = Check("pass", "Манифест прочитан. Параметры проверки зафиксированы.", identity)
    identity["paper"] = manifest.paper
    identity["cover_for"] = asdict(manifest.cover_for) if manifest.cover_for is not None else None
    identity["binding"] = (manifest.print_spec.binding if manifest.print_spec else None) or "left"
    if manifest.print_spec is None:
        checks["print_geometry"] = Check("skipped", "ТЗ типографии для проверки геометрии не задано.")
    if not manifest.chapters:
        checks["chapter_text"] = Check("skipped", "В манифесте нет глав для сверки с PDF.")
    elif not manifest.chapter_text:
        checks["chapter_text"] = Check("skipped", "В манифесте не заданы утверждённые тексты глав.")
    if manifest.toc is None:
        checks["toc"] = Check("skipped", "Сверка оглавления в манифесте не настроена.")
    if manifest.cover_for is None:
        checks["cover_link"] = (
            Check("skipped", "Связь обложки с блоком в манифесте не задана.") if interior_report is None
            else Check("fail", "Передан --interior-report, но в манифесте нет cover_for.")
        )
    if compile_approved_book(checks, manifest, identity, pdf):
        inspect_pdf(checks, pdf, manifest.trim_mm, manifest.expected_pages, manifest.font_prefixes,
                    manifest.min_ppi, manifest.print_spec)
        if checks["pdf"].status == "pass":
            chapter_order = checks["chapter_order"].details
            pages = checks["pdf"].details["pages"]
            if manifest.chapter_text:
                record(checks, "chapter_text", check_chapter_text, pdf, manifest, chapter_order["starts"], pages)
            if manifest.toc is not None:
                record(checks, "toc", inspect_toc, pdf, manifest.toc, chapter_order["toc_targets"], pages)
            if manifest.cover_for is not None:
                record(checks, "cover_link", inspect_cover_link, pdf, manifest, interior_report, pages)
    reviews = []
    actual_sha256 = checks["pdf"].details.get("sha256")
    layout_diagnostic = "\n".join(
        f"Приёмка заблокирована {reason}. {checks[key].summary}"
        for key, reason in PDF_LAYOUT_CHECKS.items() if checks[key].status == "fail"
    )
    report_directory = pdf.parent.resolve()
    for review in manifest.reviews:
        entry = dict(review)
        if (entry.get("scope"), entry["status"]) == ("pdf", "pass"):
            bind_pdf_review(manifest.root, entry, actual_sha256)
            if layout_diagnostic:
                diagnostic = "\n".join(filter(None, (entry.get("diagnostic"), layout_diagnostic)))
                entry.update(status="fail", declared_status="pass", diagnostic=diagnostic)
        if review.get("path"):
            target = manifest.root / review["path"]
            try:
                relative = Path(os.path.relpath(target, report_directory)).as_posix()
            except ValueError:
                entry["link"] = target.as_uri()
            else:
                entry["link"] = quote(relative)
        reviews.append(entry)
    checks["pdf_acceptance"] = check_pdf_acceptance(reviews, layout_diagnostic)
    return str(manifest.entry), identity, reviews


def inspect_draft(checks, args, pdf):
    checks["print_geometry"] = Check("skipped", "Для проверки геометрии по ТЗ укажи манифест.")
    checks["chapter_text"] = Check("skipped", "Для сверки текста глав с PDF укажи манифест с утверждёнными текстами.")
    checks["toc"] = Check("skipped", "Для сверки оглавления укажи манифест с полем toc.")
    checks["cover_link"] = Check("skipped", "Для сверки обложки с блоком укажи манифест с полем cover_for.")
    source = args.source.absolute()
    try:
        source = source.resolve()
    except (OSError, RuntimeError) as error:
        checks["compile"] = Check("fail", f"Не удалось определить путь к исходнику: {error}")
        return str(source)
    if record(checks, "compile", compile_book, source, pdf).status == "pass":
        inspect_pdf(checks, pdf, args.trim_mm, args.expected_pages, args.font_prefix, args.min_ppi)
    return str(source)


def table_cell(text):
    return " ".join(text.splitlines()).replace("|", "\\|")


def write_reports(output, report, labels):
    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = ["# Отчёт по сборке книги", "", f"Автоматические проверки — **{report['status']}**.", ""]
    if report["manifest"]:
        lines += ["Режим — сборка по манифесту.", ""]
        if report["manifest"]["sha256"]:
            lines += [f"SHA-256 манифеста — `{report['manifest']['sha256']}`", ""]
    else:
        lines += ["Режим — пробная сборка. Проверки ограничены техническими параметрами PDF.", ""]
    if report["pdf_sha256"]:
        pdf_label = "PDF"
        if any(report["checks"].get(key, {}).get("status") == "fail"
               for key in (*PDF_LAYOUT_CHECKS, "pdf_acceptance")):
            pdf_label = "Пробный PDF сохранён для просмотра"
        lines += [f"{pdf_label} — `book.pdf`", f"SHA-256 — `{report['pdf_sha256']}`", ""]
    if report["paper"]:
        lines += [f"Бумага блока — {table_cell(report['paper'])}", ""]
    if report["checks"]["spreads"]["status"] == "pass":
        lines += ["[Просмотр разворотов](spreads.html)", ""]
    lines += ["| Проверка | Статус | Результат |", "| --- | --- | --- |"]
    diagnostics = report["checks"]["compile"]["details"].get("diagnostics")
    for key, check in report["checks"].items():
        summary = table_cell(check["summary"])
        lines.append(f"| {labels[key]} | {check['status']} | {summary} |")
    if diagnostics:
        lines += ["", "## Диагностика Typst", "", *("    " + line for line in diagnostics.splitlines())]
    if report["reviews"]:
        review_labels = {
            "pass": "Пройдено", "pending": "Открыто", "not_applicable": "Неприменимо",
            "fail": "Ошибка подтверждения",
        }
        review_scopes = {"inputs": "Исходники", "pdf": "PDF"}
        lines += ["", "## Ручная приёмка по манифесту", "",
                  "Для приёмки PDF сверяется SHA-256, проверяются пустые страницы и обрезной формат. "
                  "При наличии утверждённых текстов проверяется также содержание глав в PDF. "
                  "По параметрам манифеста дополнительно сверяются вылеты, безопасные поля, оглавление и связь обложки с блоком. "
                  "Допуск в печать согласуется отдельно.",
                  "", "| Этап | Область | Статус | Подтверждение | Примечание |", "| --- | --- | --- | --- | --- |"]
        for review in report["reviews"]:
            evidence = f"[Документ]({review['link']})" if review.get("link") else ""
            scope = review_scopes.get(review.get("scope"), "")
            remark = review.get("diagnostic", review.get("note", ""))
            lines.append(f"| {table_cell(review['name'])} | {scope} | {review_labels[review['status']]} | "
                         f"{evidence} | {table_cell(remark)} |")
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
    labels = {}
    if args.manifest is not None:
        labels.update({
            "manifest": "Манифест сборки",
            "files_before": "Утверждённые версии и SHA-256 до сборки",
        })
    labels["compile"] = "Сборка Typst"
    if args.manifest is not None:
        labels.update({
            "dependencies": "Фактические входы Typst",
            "chapter_order": "Порядок глав",
            "files_after": "Целостность манифеста и входов после сборки",
        })
    labels.update({
        "pdf": "Чтение PDF",
        "page_count": "Количество страниц",
        "trim": "Обрезной формат",
        "print_geometry": "Геометрия по ТЗ типографии",
        "safe_margins": "Безопасные поля текста",
        "fonts": "Шрифты",
        "raster_inventory": "Растры",
        "image_resolution": "Разрешение растров",
        "blank_pages": "Пустые страницы PDF",
        "chapter_text": "Сверка текста глав с PDF",
        "toc": "Оглавление",
        "cover_link": "Связь обложки с блоком",
        "renders": "Рендеры страниц",
        "spreads": "Обзор разворотов",
        "visual_review": "Визуальная приёмка",
        "pdf_x": "PDF/X и цветовые параметры",
    })
    if args.manifest is not None:
        labels["pdf_acceptance"] = "Приёмка PDF и сверка SHA-256"
    checks = {key: Check("skipped", "Пропущено после ошибки предыдущего этапа.") for key in labels}
    checks["visual_review"] = Check("skipped", "Просмотри готовый PDF и развороты вручную.")
    checks["pdf_x"] = Check("skipped", "Для проверки PDF/X, ICC и цвета используй согласованный с типографией валидатор.")
    pdf = output / "book.pdf"
    if args.manifest is not None:
        source, manifest_info, reviews = inspect_with_manifest(checks, args.manifest, pdf, args.interior_report)
    else:
        source = inspect_draft(checks, args, pdf)
        manifest_info, reviews = None, []
    metadata = manifest_info or {}
    if checks["renders"].status == "pass":
        record(checks, "spreads", build_spread_review, output, checks["pdf"].details["pages"],
               metadata.get("binding", "left"), args.compare_pdf)
    status = "fail" if any(check.status == "fail" for check in checks.values()) else "pass"
    report = {
        "status": status, "source": source, "command": [sys.executable, *sys.argv],
        "manifest": manifest_info, "reviews": reviews,
        "pdf_sha256": checks["pdf"].details.get("sha256"),
        "paper": metadata.get("paper"), "cover_for": metadata.get("cover_for"),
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
