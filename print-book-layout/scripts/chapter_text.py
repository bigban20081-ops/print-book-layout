"""Compare approved chapter text with ordered text extracted from the finished PDF."""

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass

from book_manifest import BookManifest, read_approved_chapter_text


PARAGRAPH_BREAK = re.compile(r"\n(?:[^\S\n]*\n)+")
FOLIO_LINE = re.compile(r"[0-9]+|[IVXLCDM]+", re.IGNORECASE | re.ASCII)
WORD_HYPHEN = re.compile(r"(?<=[^\W_])(?:[-\u00ad\u2010\u2011][ \t]*(?:\n[ \t\n]*)?)(?=[^\W_])")
TRAILING_HYPHEN = re.compile(r"[^\W_][-\u00ad\u2010\u2011]\Z")
WORD_START = re.compile(r"\s*([^\W_]+(?:[-\u00ad\u2010\u2011][^\W_]+)*)")
FORMAT_MARKS = str.maketrans("", "", "\u00ad\u200b\u2060\ufeff")


class ChapterTextError(ValueError):
    """The approved text and its PDF page ranges could not be verified."""


@dataclass(frozen=True)
class TextBlock:
    number: int
    words: str
    preview: str


def _words(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold()
    # Soften discretionary line breaks and keep compounds comparable across line wraps.
    text = WORD_HYPHEN.sub("", text).translate(FORMAT_MARKS)
    return " ".join(re.findall(r"[^\W_]+", text))


def _blocks(manifest: BookManifest, chapter: str) -> list[TextBlock]:
    text = read_approved_chapter_text(manifest, chapter).replace("\r\n", "\n").replace("\r", "\n")
    blocks = []
    for number, paragraph in enumerate(PARAGRAPH_BREAK.split(text.strip()), 1):
        words = _words(paragraph)
        if words:
            preview = " ".join(paragraph.split())
            blocks.append(TextBlock(number, words, preview if len(preview) <= 100 else preview[:99] + "…"))
    if not blocks:
        raise ChapterTextError(f"Эталон {manifest.chapter_text[chapter]} не содержит абзацев для сверки.")
    return blocks


def _pdf_pages(extracted: str, page_count: int) -> list[str]:
    pages = extracted.split("\f")
    if len(pages) == page_count + 1 and not pages[-1].strip():
        pages.pop()
    if len(pages) != page_count:
        raise ChapterTextError(f"pdftotext вернул {len(pages)} полос текста, ожидалось {page_count}.")
    return pages


def _without_edge_folios(page: str) -> str:
    lines = page.strip().splitlines()
    if len(lines) > 1 and FOLIO_LINE.fullmatch(lines[0].strip()):
        lines.pop(0)
    if len(lines) > 1 and FOLIO_LINE.fullmatch(lines[-1].strip()):
        lines.pop()
    return "\n".join(lines)


def _page_stream(pages: list[str], starts: list[int], ignore_edge_folios: bool) -> tuple[str, list[int]]:
    pages = [_without_edge_folios(page) if ignore_edge_folios else page for page in pages]
    opening_pages = set(starts)
    for index in range(len(pages) - 1):
        if index + 2 in opening_pages:
            continue
        end = pages[index].rstrip()
        continuation = WORD_START.match(pages[index + 1])
        if continuation and TRAILING_HYPHEN.search(end):
            pages[index] = end + continuation[1]
            pages[index + 1] = pages[index + 1][continuation.end():]

    parts = []
    offsets = [0]
    for page in pages:
        part = " " + _words(page)
        parts.append(part)
        offsets.append(offsets[-1] + len(part))
    return "".join(parts) + " ", offsets


def _match_pages(manifest: BookManifest, blocks: list[list[TextBlock]], starts: list[int],
                 pages: list[str], ignore_edge_folios: bool) -> list[dict]:
    stream, offsets = _page_stream(pages, starts, ignore_edge_folios)
    # A chapter may end on the start page of the next one. Use the same cursor so
    # repeated words, paragraphs or chapters cannot reuse the same occurrence.
    ends = [*starts[1:], len(pages)]
    reports = []
    cursor = 0
    for chapter, expected, first_page, last_page in zip(manifest.chapters, blocks, starts, ends):
        cursor = max(cursor, offsets[first_page - 1])
        missing = []
        for block in expected:
            pattern = f" {block.words} "
            found = stream.find(pattern, cursor, offsets[last_page] + 1)
            if found < 0:
                missing.append({"block": block.number, "preview": block.preview})
            else:
                cursor = found + len(pattern) - 1
        reports.append({
            "chapter": chapter, "reference": manifest.chapter_text[chapter],
            "first_page": first_page, "last_page": last_page,
            "checked_blocks": len(expected), "missing_blocks": missing,
        })
    return reports


def compare_chapter_text(manifest: BookManifest, starts: list[int], page_count: int,
                         extract_text: Callable[[str], str]) -> tuple[str, str, dict]:
    if (len(starts) != len(manifest.chapters) or starts != sorted(starts)
            or any(not 1 <= page <= page_count for page in starts)):
        raise ChapterTextError("Физические позиции глав не согласуются с готовым PDF.")

    blocks = [_blocks(manifest, chapter) for chapter in manifest.chapters]
    checked = sum(map(len, blocks))
    best = None
    for mode in ("default", "layout", "raw"):
        pages = _pdf_pages(extract_text(mode), page_count)
        for ignore_edge_folios in (False, True):
            chapters = _match_pages(manifest, blocks, starts, pages, ignore_edge_folios)
            missing = sum(len(chapter["missing_blocks"]) for chapter in chapters)
            details = {
                "checked_blocks": checked, "missing_count": missing, "chapters": chapters,
                "extraction": mode, "ignored_edge_folios": ignore_edge_folios,
            }
            if missing == 0:
                return "pass", f"Текст всех {len(chapters)} глав найден в порядке рукописи. Проверено блоков: {checked}.", details
            if best is None or missing < best["missing_count"]:
                best = details

    examples = []
    for chapter in best["chapters"]:
        if chapter["missing_blocks"]:
            numbers = ", ".join(str(block["block"]) for block in chapter["missing_blocks"][:5])
            examples.append(f"{chapter['chapter']} — блоки {numbers}")
    summary = (f"Не совпали с PDF {best['missing_count']} из {checked} блоков утверждённого текста. "
               f"Примеры — {', '.join(examples[:5])}.")
    return "fail", summary, best
