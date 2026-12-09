"""Check PDF text boxes against the printer's insets from TrimBox."""

import math
from xml.etree import ElementTree

from book_manifest import PrintSpec
from print_geometry import MM_PER_PT, SIDES, SIDE_LABELS, PageBoxes


XHTML = {"html": "http://www.w3.org/1999/xhtml"}


class SafeMarginsError(ValueError):
    """The PDF text positions and print geometry could not be reconciled."""


def _trim_on_text_page(page: PageBoxes) -> tuple[float, float, float, float]:
    """Return displayed left/top/right/bottom relative to the MediaBox origin."""
    media_left, media_bottom, media_right, media_top = page.media
    left, bottom, right, top = page.trim
    width, height = media_right - media_left, media_top - media_bottom
    offsets = (media_top - top, media_right - right, bottom - media_bottom, left - media_left)
    turns = page.rotation // 90
    top, right, bottom, left = (offsets[(index - turns) % 4] for index in range(4))
    if turns % 2:
        width, height = height, width
    return left, top, width - right, height - bottom


def _page_words(element: ElementTree.Element, page: PageBoxes):
    width, height = float(element.attrib["width"]), float(element.attrib["height"])
    media_width = page.media[2] - page.media[0]
    media_height = page.media[3] - page.media[1]
    # Poppler reports the size before rotation, but its text coordinates are rotated.
    if not (abs(width - media_width) <= 0.02 and abs(height - media_height) <= 0.02):
        raise SafeMarginsError(f"Координаты текста на странице {page.page} не согласуются с MediaBox.")
    for word in element.findall("html:word", XHTML):
        text = "".join(word.itertext()).strip()
        if not text:
            continue
        left, top, right, bottom = (float(word.attrib[edge]) for edge in ("xMin", "yMin", "xMax", "yMax"))
        if not all(map(math.isfinite, (left, top, right, bottom))) or left > right or top > bottom:
            raise SafeMarginsError(f"Некорректные координаты слова на физической странице {page.page}.")
        yield text, (left, top, right, bottom)


def check_safe_margins(bbox_xml: str, boxes: list[PageBoxes], spec: PrintSpec) -> tuple[str, str, dict]:
    try:
        document = ElementTree.fromstring(bbox_xml)
    except ElementTree.ParseError as error:
        raise SafeMarginsError(f"Не удалось прочитать координаты текста pdftotext: {error}.") from None
    elements = document.findall("html:body/html:doc/html:page", XHTML)
    if not boxes or len(boxes) != len(elements):
        raise SafeMarginsError(f"Текстовые рамки получены для {len(elements)} из {len(boxes)} страниц.")

    violations = []
    checked_words = 0
    without_words = []
    for page, element in zip(boxes, elements):
        trim_left, trim_top, trim_right, trim_bottom = _trim_on_text_page(page)
        insets = spec.physical_safe_mm(page.page)
        page_words = 0
        try:
            for text, (left, top, right, bottom) in _page_words(element, page):
                page_words += 1
                distances = (top - trim_top, trim_right - right, trim_bottom - bottom, left - trim_left)
                for side, points in zip(SIDES, distances):
                    distance = points * MM_PER_PT
                    shortfall = insets[side] - distance
                    if shortfall > spec.tolerance_mm:
                        violations.append({
                            "page": page.page, "text": text, "side": side,
                            "actual_mm": round(distance, 3), "minimum_mm": insets[side],
                            "shortfall_mm": round(shortfall, 3),
                            "bbox_pt": [left, top, right, bottom],
                        })
        except (ValueError, KeyError) as error:
            if isinstance(error, SafeMarginsError):
                raise
            raise SafeMarginsError(f"Некорректные рамки текста на физической странице {page.page}: {error}.") from None
        checked_words += page_words
        if not page_words:
            without_words.append(page.page)

    details = {
        "checked_words": checked_words, "pages_without_text": without_words,
        "tolerance_mm": spec.tolerance_mm, "safe_mm": spec.safe_mm, "violations": violations,
    }
    if checked_words == 0:
        return "fail", "В PDF нет извлекаемых слов для проверки безопасных полей.", details
    if violations:
        worst = sorted(violations, key=lambda violation: violation["shortfall_mm"], reverse=True)[:5]
        examples = ", ".join(
            f"стр. {item['page']} «{item['text']}», {SIDE_LABELS[item['side']]} "
            f"{item['actual_mm']:g} вместо минимум {item['minimum_mm']:g} мм" for item in worst
        )
        return "fail", f"Нарушений безопасных полей: {len(violations)}. {examples}.", details
    return "pass", f"Безопасные поля соблюдены. Проверено слов: {checked_words}.", details
