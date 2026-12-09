"""Measure the visible PDF page geometry against a printer's job specification."""

import math
import re
from dataclasses import dataclass

from book_manifest import DEFAULT_GEOMETRY_TOLERANCE_MM, PrintSpec


MM_PER_PT = 25.4 / 72
SIDES = ("top", "right", "bottom", "left")
SIDE_LABELS = {"top": "верх", "right": "право", "bottom": "низ", "left": "лево"}
BOX_LINE = re.compile(r"^Page\s+(\d+)\s+(rot|MediaBox|CropBox|TrimBox|BleedBox):\s*(.*?)\s*$")
Box = tuple[float, float, float, float]


class PrintGeometryError(ValueError):
    """The effective PDF frames or page rotation could not be verified."""


@dataclass(frozen=True)
class PageBoxes:
    page: int
    rotation: int
    media: Box
    crop: Box
    trim: Box
    bleed: Box


def _parse_box(value: str) -> Box:
    left, bottom, right, top = map(float, value.split())
    if not all(map(math.isfinite, (left, bottom, right, top, right - left, top - bottom))):
        raise ValueError("неконечные координаты")
    if right <= left or top <= bottom:
        raise ValueError("нулевой или отрицательный размер рамки")
    return left, bottom, right, top


def read_page_boxes(pdfinfo_stdout: str, page_count: int) -> list[PageBoxes]:
    rows = {page: {} for page in range(1, page_count + 1)}
    for line in pdfinfo_stdout.splitlines():
        match = BOX_LINE.fullmatch(line)
        if match is None:
            continue
        number, name, value = match.groups()
        page = int(number)
        if page not in rows or name in rows[page]:
            raise PrintGeometryError(f"Неоднозначные данные pdfinfo для физической страницы {page}: {name}.")
        rows[page][name] = value

    pages = []
    for page, data in rows.items():
        try:
            rotation = int(data["rot"]) % 360
            if rotation not in (0, 90, 180, 270):
                raise ValueError(f"неподдерживаемый поворот {rotation}°")
            media, crop, trim, bleed = (_parse_box(data[key]) for key in ("MediaBox", "CropBox", "TrimBox", "BleedBox"))
        except (KeyError, ValueError) as error:
            raise PrintGeometryError(f"Не удалось проверить рамки PDF на физической странице {page}: {error}.") from None
        pages.append(PageBoxes(page, rotation, media, crop, trim, bleed))
    return pages


def _size_mm(box: Box, rotation: int) -> tuple[float, float]:
    width = (box[2] - box[0]) * MM_PER_PT
    height = (box[3] - box[1]) * MM_PER_PT
    return (height, width) if rotation in (90, 270) else (width, height)


def _size_mismatch(actual, expected, tolerance) -> bool:
    return any(abs(observed - target) > tolerance for observed, target in zip(actual, expected))


def trim_check(page_boxes: list[PageBoxes], expected_trim_mm: tuple[float, float],
               tolerance: float = DEFAULT_GEOMETRY_TOLERANCE_MM) -> tuple[str, str, dict]:
    observed = []
    mismatches = []
    for page in page_boxes:
        actual = _size_mm(page.trim, page.rotation)
        observed.append({"page": page.page, "mm": [round(mm, 3) for mm in actual], "rotation": page.rotation})
        if _size_mismatch(actual, expected_trim_mm, tolerance):
            mismatches.append(page.page)

    summary = f"Эффективный TrimBox {expected_trim_mm[0]:g} × {expected_trim_mm[1]:g} мм, допуск ±{tolerance:g} мм."
    if mismatches:
        examples = ", ".join(f"{number} ({observed[number - 1]['mm'][0]:g} × {observed[number - 1]['mm'][1]:g} мм)"
                             for number in mismatches[:10])
        summary += f" Расхождение на физических страницах {examples}."
        if len(mismatches) > 10:
            summary += f" Всего страниц с расхождением: {len(mismatches)}."
    return "fail" if mismatches else "pass", summary, {
        "expected_mm": expected_trim_mm, "tolerance_mm": tolerance, "pages": observed, "mismatches": mismatches,
    }


def _bleed_mm(page: PageBoxes) -> dict[str, float]:
    # Count only the area that survives all page frames. Negative values mean the trim itself is clipped.
    bounds = (page.bleed, page.crop, page.media)
    left = max(box[0] for box in bounds)
    bottom = max(box[1] for box in bounds)
    right = min(box[2] for box in bounds)
    top = min(box[3] for box in bounds)
    distances = (top - page.trim[3], right - page.trim[2], page.trim[1] - bottom, page.trim[0] - left)
    turns = page.rotation // 90
    return {side: distances[(index - turns) % 4] * MM_PER_PT for index, side in enumerate(SIDES)}


def print_geometry_check(page_boxes: list[PageBoxes], print_spec: PrintSpec) -> tuple[str, str, dict]:
    observed = []
    mismatches = []
    for page in page_boxes:
        media = _size_mm(page.media, page.rotation)
        bleed = _bleed_mm(page)
        target_bleed = print_spec.physical_bleed_mm(page.page)
        wrong_size = _size_mismatch(media, print_spec.media_mm, print_spec.tolerance_mm)
        wrong_sides = [side for side in SIDES if abs(bleed[side] - target_bleed[side]) > print_spec.tolerance_mm]
        measured = {
            "page": page.page, "rotation": page.rotation,
            "media_mm": [round(mm, 3) for mm in media],
            "bleed_mm": {side: round(value, 3) for side, value in bleed.items()},
            "expected_bleed_mm": target_bleed,
        }
        observed.append(measured)
        if wrong_size or wrong_sides:
            mismatches.append({"page": page.page, "media": wrong_size, "bleed_sides": wrong_sides})

    width, height = print_spec.media_mm
    summary = (f"ТЗ «{print_spec.source}». MediaBox {width:g} × {height:g} мм, "
               f"вылеты по каждой стороне, допуск ±{print_spec.tolerance_mm:g} мм.")
    if mismatches:
        examples = []
        for error in mismatches[:5]:
            number = error["page"]
            page = observed[number - 1]
            problems = []
            if error["media"]:
                actual_width, actual_height = page["media_mm"]
                problems.append(f"MediaBox {actual_width:g} × {actual_height:g} мм")
            for side in error["bleed_sides"]:
                actual = page["bleed_mm"][side]
                target = page["expected_bleed_mm"][side]
                problems.append(f"{SIDE_LABELS[side]} {actual:g} вместо {target:g} мм")
            examples.append(f"{number} ({', '.join(problems)})")
        summary += f" Расхождение на физических страницах {', '.join(examples)}."
        if len(mismatches) > 5:
            summary += f" Всего страниц с расхождением: {len(mismatches)}."
    return "fail" if mismatches else "pass", summary, {
        "source": print_spec.source, "tolerance_mm": print_spec.tolerance_mm, "binding": print_spec.binding,
        "expected_media_mm": print_spec.media_mm, "expected_bleed_mm": print_spec.bleed_mm,
        "pages": observed, "mismatches": mismatches,
    }
