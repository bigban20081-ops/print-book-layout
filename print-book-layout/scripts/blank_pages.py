"""Find visually blank pages and pages containing only a folio."""

from math import ceil, floor, isfinite
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryFile
from typing import BinaryIO
from xml.etree import ElementTree


SCAN_DPI = 120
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
    if (bottom > height / 8 and top < height * 7 / 8) or bottom - top > 24 or right - left > width / 8:
        return None

    # The text box describes font metrics. Allow two pixels for ink overhang and rounding.
    pixels_per_point = SCAN_DPI / 72
    return (floor(left * pixels_per_point) - 2, floor(top * pixels_per_point) - 2,
            ceil(right * pixels_per_point) + 2, ceil(bottom * pixels_per_point) + 2)


def _folio_boxes(pdf: Path, page_count: int) -> list[Box | None]:
    try:
        result = subprocess.run(
            ["pdftotext", "-bbox", str(pdf), "-"], capture_output=True, check=True,
            env={**os.environ, "LC_ALL": "C"},
        )
        doc = ElementTree.fromstring(result.stdout)
        pages = doc.findall("html:body/html:doc/html:page", XHTML)
        if len(pages) != page_count:
            raise ValueError(f"получено страниц {len(pages)}, ожидалось {page_count}")
        return [_folio_box(page) for page in pages]
    except subprocess.CalledProcessError as error:
        detail = error.stderr[:4096].decode("utf-8", errors="replace").strip()
        raise BlankPageCheckError(f"pdftotext завершился с кодом {error.returncode}. {detail}".strip()) from None
    except (ElementTree.ParseError, KeyError, OSError, ValueError) as error:
        raise BlankPageCheckError(f"Не удалось проверить координаты номеров страниц через pdftotext: {error}") from None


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


def _is_solid_page(stream: BinaryIO, page: int, folio: Box | None) -> bool:
    # pdftoppm emits a minimal P6 header followed immediately by the RGB bytes.
    magic = stream.readline(16)
    if not magic:
        raise BlankPageCheckError(f"Poppler не вернул растр страницы {page}.")
    dimensions = re.fullmatch(rb"([1-9][0-9]*)[ \t]+([1-9][0-9]*)\r?\n", stream.readline(128))
    maximum = stream.readline(16)
    if magic not in (b"P6\n", b"P6\r\n") or dimensions is None or maximum not in (b"255\n", b"255\r\n"):
        raise BlankPageCheckError(f"Некорректный заголовок растра PPM страницы {page}.")

    width, height = (int(value) for value in dimensions.groups())
    color = None
    solid = True
    # Fractional page dimensions can leave a one-pixel white border at rasterization.
    border = int(width > 2 and height > 2)
    if folio is not None:
        left, top, right, bottom = folio
        left = max(border, min(left, width - border))
        right = max(border, min(right, width - border))
    for row in range(height):
        if not solid or (border and row in (0, height - 1)):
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
                if color is None:
                    color = raster[:3]
                solid = solid and raster == color * (len(raster) // 3)
            column = end
        _read_exact(stream, (width - column) * 3, page)
    return solid


def find_blank_pages(pdf: Path, page_count: int) -> list[int]:
    """Return physical page numbers whose RGB renders are solid outside any folio."""
    if page_count < 1:
        raise BlankPageCheckError("Для проверки пустых страниц нужен PDF с известным числом страниц.")

    pdf = pdf.absolute()
    folios = _folio_boxes(pdf, page_count)
    arguments = ["pdftoppm", "-r", str(SCAN_DPI), "-hide-annotations", str(pdf)]
    with TemporaryFile() as diagnostics:
        try:
            with subprocess.Popen(
                arguments, stdout=subprocess.PIPE, stderr=diagnostics, env={**os.environ, "LC_ALL": "C"}
            ) as process:
                try:
                    stream = process.stdout
                    assert stream is not None
                    blank = [page for page, folio in enumerate(folios, 1) if _is_solid_page(stream, page, folio)]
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
    return blank
