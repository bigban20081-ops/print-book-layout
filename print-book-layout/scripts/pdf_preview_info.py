"""Describe the observed properties of the PDF shown in the print preview."""

from collections import Counter
import math
from pathlib import Path
import re
from xml.etree import ElementTree

from pdf_render import CheckError, run
from print_geometry import MM_PER_PT, PrintGeometryError, _size_mm, read_page_boxes


def _dimensions(width: float, height: float) -> str:
    values = (f"{value:.2f}".rstrip("0").rstrip(".").replace(".", ",") for value in (width, height))
    return " × ".join(values) + " мм"


def _geometry_rows(pdf: Path, info: str, page_count: int) -> list[tuple[str, str]]:
    try:
        box_info = run("pdfinfo", "-f", "1", "-l", str(page_count), "-box", str(pdf)).stdout
        pages = read_page_boxes(box_info, page_count)
    except (CheckError, PrintGeometryError, OSError):
        size = re.search(
            r"^Page(?:\s+1)?\s+size:\s+(\d+(?:\.\d+)?)\s+x\s+(\d+(?:\.\d+)?)\s+pts\b",
            info,
            re.MULTILINE,
        )
        if size:
            width, height = (float(value) * MM_PER_PT for value in size.groups())
            label = "Размер первой страницы (pdfinfo)" if page_count > 1 else "Размер страницы (pdfinfo)"
            return [(label, _dimensions(width, height))]
        return [("Размеры страниц", "Не удалось прочитать рамки PDF.")]

    rows = []
    for label, box in (
        ("Размер страницы (MediaBox)", "media"),
        ("Обрезной формат (TrimBox)", "trim"),
        ("Рамка вылетов (BleedBox)", "bleed"),
        ("Область просмотра (CropBox)", "crop"),
    ):
        if box == "crop" and all(page.crop == page.media for page in pages):
            continue
        formats = Counter(_dimensions(*_size_mm(getattr(page, box), page.rotation)) for page in pages)
        if len(formats) == 1:
            value = next(iter(formats))
        else:
            value = " / ".join(f"{size} ({count} стр.)" for size, count in formats.items())
        rows.append((label, value))
    return rows


def _fonts(pdf: Path) -> str:
    unavailable = "Не удалось прочитать список шрифтов через pdffonts."
    try:
        lines = run("pdffonts", str(pdf)).stdout.splitlines()
    except (CheckError, OSError):
        return unavailable
    if len(lines) < 2 or lines[0].split()[:4] != ["name", "type", "encoding", "emb"]:
        return unavailable

    fonts: dict[str, set[str]] = {}
    for line in lines[2:]:
        row = line.split()
        if not row:
            continue
        if len(row) < 8 or row[-5] not in ("yes", "no"):
            return unavailable
        name = re.sub(r"^[A-Z]{6}\+", "", row[0])
        fonts.setdefault(name, set()).add(row[-5])
    if not fonts:
        return "Шрифты в PDF не обнаружены."

    statuses = {
        frozenset({"yes"}): "встроен",
        frozenset({"no"}): "без встраивания",
        frozenset({"yes", "no"}): "встроен для части ресурсов",
    }
    return ", ".join(f"{name} ({statuses[frozenset(fonts[name])]})" for name in sorted(fonts))


def _font_sizes(pdf: Path) -> str | None:
    try:
        xml = run("pdftohtml", "-q", "-xml", "-i", "-zoom", "1", "-stdout", str(pdf)).stdout
        specs = ElementTree.fromstring(xml).iter("fontspec")
        sizes = {float(spec.attrib["size"]) for spec in specs}
    except (CheckError, OSError, ElementTree.ParseError, KeyError, ValueError):
        return None
    measured = sorted(size for size in sizes if math.isfinite(size) and size > 0)
    return ", ".join(f"{size:g}".replace(".", ",") for size in measured) + " пт" if measured else None


def pdf_preview_rows(pdf: Path, info: str, page_count: int) -> list[tuple[str, str]]:
    rows = _geometry_rows(pdf, info, page_count)
    version = re.search(r"^PDF version:\s*(\d+\.\d+)\s*$", info, re.MULTILINE)
    rows.append(("Версия PDF", version[1] if version else "Не определена."))
    rows.append(("Шрифты", _fonts(pdf)))
    sizes = _font_sizes(pdf)
    if sizes:
        rows.append(("Кегли извлечённого текста (приблизительно)", sizes))
    return rows
