"""Find visually blank pages in the RGB raster emitted by Poppler."""

import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryFile
from typing import BinaryIO


SCAN_DPI = 120
CHUNK_PIXELS = 32_768


class BlankPageCheckError(Exception):
    """The PDF render could not be fully verified."""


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


def _is_solid_page(stream: BinaryIO, page: int) -> bool:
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
    for row in range(height):
        if border and row in (0, height - 1):
            for _ in _read_pixels(stream, width, page):
                pass
        else:
            _read_exact(stream, border * 3, page)
            for raster in _read_pixels(stream, width - 2 * border, page):
                if solid:
                    if color is None:
                        color = raster[:3]
                    solid = raster == color * (len(raster) // 3)
            _read_exact(stream, border * 3, page)
    return solid


def find_blank_pages(pdf: Path, page_count: int) -> list[int]:
    """Return one-based physical page numbers with fully solid RGB renders."""
    if page_count < 1:
        raise BlankPageCheckError("Для проверки пустых страниц нужен PDF с известным числом страниц.")

    arguments = ["pdftoppm", "-r", str(SCAN_DPI), "-hide-annotations", str(pdf.absolute())]
    with TemporaryFile() as diagnostics:
        try:
            with subprocess.Popen(
                arguments, stdout=subprocess.PIPE, stderr=diagnostics, env={**os.environ, "LC_ALL": "C"}
            ) as process:
                try:
                    stream = process.stdout
                    assert stream is not None
                    blank = [page for page in range(1, page_count + 1) if _is_solid_page(stream, page)]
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
