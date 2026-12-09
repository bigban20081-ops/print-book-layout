"""Check a cover spread against the printer template and the assembled book block."""

import json
import re
from collections.abc import Callable
from pathlib import Path


class CoverLinkError(ValueError):
    """The interior report cannot establish the version of the book block."""


def _read_interior_report(path: Path) -> dict:
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise CoverLinkError(f"Не удалось прочитать отчёт книжного блока {path}: {error}") from None

    if not isinstance(report, dict) or report.get("cover_for") is not None:
        raise CoverLinkError(f"Для обложки нужен отчёт сборки книжного блока: {path}.")
    try:
        pages = report["checks"]["page_count"]["details"]["actual"]
        digest = report["pdf_sha256"]
    except (KeyError, TypeError):
        raise CoverLinkError(f"Отчёт не содержит фактический SHA-256 или число полос блока: {path}.") from None
    paper = report.get("paper")
    if type(pages) is not int or pages < 1:
        raise CoverLinkError(f"В отчёте блока неверное число полос: {path}.")
    if not isinstance(digest, str) or re.fullmatch(r"[0-9a-f]{64}", digest) is None:
        raise CoverLinkError(f"В отчёте блока нет корректного SHA-256 PDF: {path}.")
    if not isinstance(paper, str) or not paper.strip():
        raise CoverLinkError(f"В отчёте блока не указана бумага. Задай paper в манифесте блока и пересобери его: {path}.")
    return {"status": report.get("status"), "sha256": digest, "pages": pages, "paper": paper}


def check_cover_link(spec, trim_mm: tuple[float, float], tolerance_mm: float, interior_report: Path,
                     read_pdf: Callable[[Path], dict]) -> tuple[str, str, dict]:
    """Verify the expected paperback or hardback spread against its companion PDF."""
    try:
        interior_report = interior_report.resolve()
    except (OSError, RuntimeError) as error:
        raise CoverLinkError(f"Не удалось найти отчёт книжного блока {interior_report}: {error}") from None
    reported = _read_interior_report(interior_report)
    interior_pdf = interior_report.with_name("book.pdf")
    actual = read_pdf(interior_pdf)
    expected = {"sha256": spec.pdf_sha256, "pages": spec.page_count, "paper": spec.paper}
    template_trim = (spec.back_mm + spec.spine_mm + spec.front_mm, spec.height_mm)
    mismatches = []
    diagnostics = []

    if reported["status"] != "pass":
        mismatches.append("interior_status")
        diagnostics.append("Блок не прошёл автоматические проверки сборки.")

    if reported["sha256"] != actual["sha256"] or actual["sha256"] != expected["sha256"]:
        mismatches.append("pdf_sha256")
        diagnostics.append(
            f"SHA-256 блока — в манифесте обложки {expected['sha256']}, "
            f"в отчёте {reported['sha256']}, у файла {actual['sha256']}."
        )

    if reported["pages"] != actual["pages"] or actual["pages"] != expected["pages"]:
        mismatches.append("page_count")
        diagnostics.append(
            f"Число полос блока — в манифесте обложки {expected['pages']}, "
            f"в отчёте {reported['pages']}, в PDF {actual['pages']}."
        )

    if reported["paper"] != expected["paper"]:
        mismatches.append("paper")
        diagnostics.append(f"Бумага блока — ожидалась «{expected['paper']}», в отчёте «{reported['paper']}».")

    if any(abs(template_mm - declared_mm) > tolerance_mm for template_mm, declared_mm in zip(template_trim, trim_mm)):
        mismatches.append("cover_trim")
        diagnostics.append(
            f"Размер развёртки по шаблону {template_trim[0]:g} × {template_trim[1]:g} мм, "
            f"в trim_mm указано {trim_mm[0]:g} × {trim_mm[1]:g} мм."
        )

    details = {
        "interior_report": str(interior_report), "interior_pdf": str(interior_pdf),
        "expected": expected, "reported": reported, "actual": actual,
        "template": spec.template,
        "back_mm": spec.back_mm, "spine_mm": spec.spine_mm, "front_mm": spec.front_mm,
        "height_mm": spec.height_mm, "template_trim_mm": list(template_trim),
        "declared_trim_mm": list(trim_mm), "tolerance_mm": tolerance_mm, "mismatches": mismatches,
    }
    if mismatches:
        return "fail", " ".join(diagnostics), details
    summary = (f"Обложка по шаблону «{spec.template}» соответствует блоку на {actual['pages']} стр. "
               f"Подтверждены SHA-256 PDF, бумага «{reported['paper']}» и размер развёртки.")
    return "pass", summary, details
