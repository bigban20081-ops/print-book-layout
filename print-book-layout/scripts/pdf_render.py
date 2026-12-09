"""Read physical pages and render them with Poppler."""

import hashlib
import os
import re
import struct
import subprocess


RENDER_DPI = 120
PAGE_NAME = re.compile(r"page-([0-9]+)\.png")
PNG_HEADER = b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR"
PNG_END = b"\x00\x00\x00\x00IEND\xae\x42\x60\x82"


class CheckError(Exception):
    """A tool failed or its output could not be verified."""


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


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for data in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(data)
    return digest.hexdigest()


def pdf_page_count(info):
    pages = re.search(r"^Pages:\s*(\d+)\s*$", info, re.MULTILINE)
    if not pages or int(pages[1]) < 1:
        raise CheckError("pdfinfo не подтвердил наличие страниц в PDF.")
    return int(pages[1])


def png_dimensions(path):
    if path.stat().st_size < 45:
        return None
    with path.open("rb") as stream:
        header = stream.read(24)
        stream.seek(-12, os.SEEK_END)
        if header.startswith(PNG_HEADER) and stream.read(12) == PNG_END:
            width, height = struct.unpack(">II", header[16:24])
            if width and height:
                return width, height
    return None


def render_page_images(pdf, directory):
    directory.mkdir()
    run("pdftoppm", "-r", str(RENDER_DPI), "-png", "-forcenum", str(pdf), str(directory / "page"))
    pages, invalid = [], []
    for path in sorted(directory.glob("page-*.png")):
        match = PAGE_NAME.fullmatch(path.name)
        dimensions = png_dimensions(path) if match else None
        if dimensions is None:
            invalid.append(path.name)
        else:
            pages.append((int(match[1]), path, dimensions))
    return sorted(pages), invalid
