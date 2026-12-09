"""Find visually blank pages and pages containing only a folio."""

import csv
from math import ceil, floor, isfinite
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryFile
from typing import BinaryIO
from xml.etree import ElementTree


SCAN_DPI = 120
OCR_SCALES = (3, 2, 5)
MAX_FOLIO_HEIGHT_PT = 24
OCR_BACKGROUND_TOLERANCE = 3
CHUNK_PIXELS = 32_768
XHTML = {"html": "http://www.w3.org/1999/xhtml"}
FOLIO = re.compile(
    r"\d+|(?=[MDCLXVI])M{0,3}(?:CM|CD|D?C{0,3})(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3})",
    re.IGNORECASE,
)

Box = tuple[int, int, int, int]


class BlankPageCheckError(Exception):
    """The PDF render could not be fully verified."""


def _folio_box(page: ElementTree.Element) -> Box | None:
    words = page.findall("html:word", XHTML)
    if len(words) != 1 or FOLIO.fullmatch((words[0].text or "").strip()) is None:
        return None

    width, height = (float(page.attrib[key]) for key in ("width", "height"))
    left, top, right, bottom = (float(words[0].attrib[key]) for key in ("xMin", "yMin", "xMax", "yMax"))
    if not all(map(isfinite, (width, height, left, top, right, bottom))):
        raise ValueError("неконечные координаты")
    if not (0 <= left < right <= width and 0 <= top < bottom <= height):
        return None
    # Keep body text and large display numbers out of the folio heuristic.
    if not _in_folio_area((left, top, right, bottom), width, height, MAX_FOLIO_HEIGHT_PT):
        return None

    # The text box describes font metrics. Allow two pixels for ink overhang and rounding.
    pixels_per_point = SCAN_DPI / 72
    return (floor(left * pixels_per_point) - 2, floor(top * pixels_per_point) - 2,
            ceil(right * pixels_per_point) + 2, ceil(bottom * pixels_per_point) + 2)


def _page_text(pdf: Path, page_count: int) -> list[tuple[Box | None, bool]]:
    try:
        result = subprocess.run(
            ["pdftotext", "-bbox", str(pdf), "-"], capture_output=True, check=True,
            env={**os.environ, "LC_ALL": "C"},
        )
        doc = ElementTree.fromstring(result.stdout)
        pages = doc.findall("html:body/html:doc/html:page", XHTML)
        if len(pages) != page_count:
            raise ValueError(f"получено страниц {len(pages)}, ожидалось {page_count}")
        return [(_folio_box(page), page.find("html:word", XHTML) is not None) for page in pages]
    except subprocess.CalledProcessError as error:
        detail = error.stderr[:4096].decode("utf-8", errors="replace").strip()
        raise BlankPageCheckError(f"pdftotext завершился с кодом {error.returncode}. {detail}".strip()) from None
    except (ElementTree.ParseError, KeyError, OSError, ValueError) as error:
        raise BlankPageCheckError(f"Не удалось проверить координаты номеров страниц через pdftotext: {error}") from None


def _in_folio_area(box, width, height, max_height) -> bool:
    left, top, right, bottom = box
    return (
        (bottom <= height / 8 or top >= height * 7 / 8)
        and bottom - top <= max_height
        and right - left <= width / 8
    )


def _ocr_command(arguments, page: int, data: bytes | None = None) -> bytes:
    command = arguments[0]
    try:
        return subprocess.run(
            arguments, input=data, capture_output=True, check=True, timeout=30,
            env={**os.environ, "LC_ALL": "C"},
        ).stdout
    except subprocess.CalledProcessError as error:
        detail = error.stderr[:4096].decode("utf-8", errors="replace").strip()
        raise BlankPageCheckError(
            f"{command} не проверил графический номер на странице {page} (код {error.returncode}). {detail}".strip()
        ) from None
    except (OSError, subprocess.TimeoutExpired) as error:
        raise BlankPageCheckError(f"Не удалось запустить {command} для страницы {page}: {error}") from None


def _is_graphic_folio_at_scale(pdf: Path, page: int, ink: Box, scale: int) -> bool:
    # Re-render the candidate at print resolution with breathing room for OCR.
    dpi = SCAN_DPI * scale
    pad = 18
    left, top, right, bottom = (coordinate * scale for coordinate in ink)
    x, y = max(0, left - pad), max(0, top - pad)
    image = _ocr_command([
        "pdftoppm", "-f", str(page), "-l", str(page), "-r", str(dpi), "-hide-annotations",
        "-x", str(x), "-y", str(y), "-W", str(right + pad - x), "-H", str(bottom + pad - y), str(pdf),
    ], page)

    # Try a single line and a single word, without a digit whitelist that could coerce artwork into a number.
    for mode in ("7", "8"):
        output = _ocr_command([
            "tesseract", "stdin", "stdout", "-l", "eng", "--dpi", str(dpi), "--psm", mode, "tsv",
        ], page, image)
        try:
            table = csv.DictReader(output.decode("utf-8").splitlines(), delimiter="\t", quoting=csv.QUOTE_NONE)
            fields = {"level", "text", "conf", "left", "top", "width", "height"}
            if not fields.issubset(table.fieldnames or []):
                raise ValueError("нет заголовков TSV")
            words = [row for row in table if row["level"] == "5" and (row["text"] or "").strip()]
            if len(words) != 1 or FOLIO.fullmatch(words[0]["text"].strip()) is None:
                continue
            word = words[0]
            confidence = float(word["conf"])
            word_x, word_y, word_width, word_height = (int(word[field]) for field in ("left", "top", "width", "height"))
        except (ValueError, TypeError) as error:
            raise BlankPageCheckError(f"Tesseract вернул некорректный результат для страницы {page}: {error}") from None

        if not 70 <= confidence <= 100:
            continue
        word_left, word_top = x + word_x, y + word_y
        word_right, word_bottom = word_left + word_width, word_top + word_height
        tolerance = 2 * scale
        if (word_left <= left + tolerance and word_top <= top + tolerance
                and word_right >= right - tolerance and word_bottom >= bottom - tolerance):
            return True
    return False


def _read_exact(stream: BinaryIO, size: int, page: int) -> bytes:
    data = stream.read(size)
    if len(data) != size:
        raise BlankPageCheckError(f"Poppler вернул неполный растр страницы {page}.")
    return data


def _read_pixels(stream: BinaryIO, remaining: int, page: int):
    while remaining:
        pixels = min(remaining, CHUNK_PIXELS)
        yield _read_exact(stream, pixels * 3, page)
        remaining -= pixels


def _ink_span(raster: bytes, baseline: bytes, column: int) -> tuple[int, int] | None:
    # An almost-white background on an imported image may differ from the paper by a few levels.
    first = next((i for i, (a, b) in enumerate(zip(raster, baseline)) if abs(a - b) > OCR_BACKGROUND_TOLERANCE), None)
    if first is None:
        return None
    last = len(raster) - 1 - next(
        i for i, (a, b) in enumerate(zip(reversed(raster), reversed(baseline))) if abs(a - b) > OCR_BACKGROUND_TOLERANCE
    )
    return column + first // 3, column + last // 3 + 1


def _scan_page(stream: BinaryIO, page: int, folio: Box | None, has_words: bool) -> tuple[bool, Box | None]:
    # pdftoppm emits a minimal P6 header followed immediately by the RGB bytes.
    magic = stream.readline(16)
    if not magic:
        raise BlankPageCheckError(f"Poppler не вернул растр страницы {page}.")
    dimensions = re.fullmatch(rb"([1-9][0-9]*)[ \t]+([1-9][0-9]*)\r?\n", stream.readline(128))
    maximum = stream.readline(16)
    if magic not in (b"P6\n", b"P6\r\n") or dimensions is None or maximum not in (b"255\n", b"255\r\n"):
        raise BlankPageCheckError(f"Некорректный заголовок растра PPM страницы {page}.")

    width, height = (int(value) for value in dimensions.groups())
    max_height = MAX_FOLIO_HEIGHT_PT * SCAN_DPI / 72
    color = None
    ink = None
    has_marks = False
    has_content = False
    # Fractional page dimensions can leave a one-pixel white border at rasterization.
    border = int(width > 2 and height > 2)
    if folio is not None:
        left, top, right, bottom = folio
        left = max(border, min(left, width - border))
        right = max(border, min(right, width - border))
    for row in range(height):
        if has_content or (border and row in (0, height - 1)):
            for _ in _read_pixels(stream, width, page):
                pass
            continue

        spans = ((border, width - border),)
        if folio is not None and top <= row < bottom:
            spans = ((border, left), (right, width - border))
        column = 0
        for start, end in spans:
            _read_exact(stream, (start - column) * 3, page)
            for raster in _read_pixels(stream, end - start, page):
                raster_column = start
                start += len(raster) // 3
                if has_content:
                    continue
                if color is None:
                    color = raster[:3]
                baseline = color * (len(raster) // 3)
                if raster == baseline:
                    continue
                has_marks = True
                if has_words or not _in_folio_area((0, row, 0, row + 1), width, height, max_height):
                    has_content = True
                    continue
                span = _ink_span(raster, baseline, raster_column)
                if span is None:
                    continue
                first, last = span
                if ink is None:
                    ink = (first, row, last, row + 1)
                else:
                    ink = (min(ink[0], first), ink[1], max(ink[2], last), row + 1)
                has_content = not _in_folio_area(ink, width, height, max_height)
            column = end
        _read_exact(stream, (width - column) * 3, page)
    return not has_marks, None if has_content else ink


def find_blank_pages(pdf: Path, page_count: int) -> list[int]:
    """Return physical page numbers whose RGB renders are solid outside any folio."""
    if page_count < 1:
        raise BlankPageCheckError("Для проверки пустых страниц нужен PDF с известным числом страниц.")

    pdf = pdf.absolute()
    text = _page_text(pdf, page_count)
    arguments = ["pdftoppm", "-r", str(SCAN_DPI), "-hide-annotations", str(pdf)]
    with TemporaryFile() as diagnostics:
        try:
            blank = []
            candidates = []
            with subprocess.Popen(
                arguments, stdout=subprocess.PIPE, stderr=diagnostics, env={**os.environ, "LC_ALL": "C"}
            ) as process:
                try:
                    stream = process.stdout
                    assert stream is not None
                    for page, (folio, has_words) in enumerate(text, 1):
                        solid, ink = _scan_page(stream, page, folio, has_words)
                        if solid:
                            blank.append(page)
                        elif ink is not None:
                            candidates.append((page, ink))
                    if stream.read(1):
                        raise BlankPageCheckError(
                            f"Poppler вернул больше растров, чем страниц в PDF ({page_count})."
                        )
                    code = process.wait()
                    if code != 0:
                        raise BlankPageCheckError(f"Poppler завершил проверку страниц с кодом {code}.")
                finally:
                    if process.poll() is None:
                        process.kill()
        except BlankPageCheckError as error:
            diagnostics.seek(0)
            detail = diagnostics.read(4096).decode("utf-8", errors="replace").strip()
            if detail:
                raise BlankPageCheckError(f"{error}\n{detail}") from None
            raise
        except OSError as error:
            raise BlankPageCheckError(f"Не удалось проверить пустые страницы через pdftoppm: {error}") from None
    for page, ink in candidates:
        # A second raster scale can resolve gaps and dots in very small glyphs.
        if any(_is_graphic_folio_at_scale(pdf, page, ink, scale) for scale in OCR_SCALES):
            blank.append(page)
    return sorted(blank)
