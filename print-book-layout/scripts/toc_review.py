"""Check printed TOC entries and their PDF destinations against chapter starts."""

import math
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlsplit
from xml.etree import ElementTree


LEADERS = " .·‧•"
FORMAT_MARKS = str.maketrans("", "", "\u00ad\u200b\u2060\ufeff")
ISSUE_LABELS = {
    "missing_entry": "строка не найдена",
    "ambiguous_entry": "найдено несколько строк",
    "entry_order": "нарушен порядок глав",
    "printed_folio": "неверный печатный номер",
    "unresolved_link_row": "не удалось однозначно определить строку для проверки ссылки",
    "missing_link": "нет внутренней ссылки",
    "link_destination": "неверная цель ссылки",
}


class TocReviewError(ValueError):
    """The TOC sources or their page references cannot be verified."""


@dataclass(frozen=True)
class LinkRow:
    text: str
    links: tuple[int | None, ...]


def _normalize(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).translate(FORMAT_MARKS).split())


def _folio_in_row(line: str, title: str) -> str | None:
    if not line.startswith(title):
        return None
    tail = line[len(title):]
    if not tail or tail[0] not in LEADERS:
        return None
    folio = tail.lstrip(LEADERS)
    return folio if folio and " " not in folio else None


def _internal_link(node: ElementTree.Element) -> tuple[bool, int | None]:
    href = node.get("href", "")
    try:
        link = urlsplit(href)
    except ValueError:
        return False, None
    if link.scheme or link.netloc or link.query or "#" not in href:
        return False, None
    if link.path and not link.path.endswith(".html"):
        return False, None
    fragment = link.fragment
    return True, int(fragment) if fragment.isascii() and fragment.isdecimal() else None


def _link_rows(document: str, toc_pages: tuple[int, ...]) -> dict[int, list[LinkRow]]:
    """Read text and internal links from Poppler's visible text runs."""
    try:
        root = ElementTree.fromstring(document)
        if root.tag != "pdf2xml":
            raise ValueError("корневой элемент XML должен быть pdf2xml")
        result = {}
        for node in root.findall("page"):
            number = int(node.attrib["number"])
            if number not in toc_pages:
                continue
            if number in result:
                raise ValueError(f"повтор страницы {number}")
            runs = []
            for text in node.findall("text"):
                body = _normalize("".join(text.itertext()))
                if not body:
                    continue
                top, left = (float(text.attrib[key]) for key in ("top", "left"))
                if not math.isfinite(top) or not math.isfinite(left):
                    raise ValueError(f"неверные координаты на странице {number}")
                links = []
                for anchor in text.iter("a"):
                    internal, destination = _internal_link(anchor)
                    if internal:
                        links.append(destination)
                runs.append((top, left, body, links))
            rows = []
            active = []
            for run in sorted(runs, key=lambda value: value[:2]):
                if active and run[0] - active[0][0] > 1:
                    rows.append(_combine_link_row(active))
                    active = []
                active.append(run)
            if active:
                rows.append(_combine_link_row(active))
            result[number] = rows
        if set(result) != set(toc_pages):
            raise ValueError("нет всех страниц оглавления")
        return result
    except (ElementTree.ParseError, KeyError, ValueError) as error:
        raise TocReviewError(f"Не удалось проверить внутренние ссылки оглавления через pdftohtml: {error}.") from None


def _combine_link_row(runs) -> LinkRow:
    ordered = sorted(runs, key=lambda run: run[1])
    return LinkRow(" ".join(run[2] for run in ordered), tuple(dict.fromkeys(
        destination for run in ordered for destination in run[3]
    )))


def _validate_positions(spec, chapters: list[dict], page_count: int) -> list[tuple[str, str, int, str]]:
    if (not spec.pages or tuple(sorted(set(spec.pages))) != spec.pages
            or any(not 1 <= page <= page_count for page in spec.pages)):
        raise TocReviewError("Физические страницы оглавления не согласуются с готовым PDF.")
    if spec.links not in ("if_present", "required"):
        raise TocReviewError("Режим проверки ссылок оглавления должен быть if_present или required.")
    names = [entry.get("chapter") for entry in chapters]
    if not names or len(set(names)) != len(names) or set(names) != set(spec.entries):
        raise TocReviewError("Список глав оглавления не согласуется с метками глав в PDF.")

    entries = []
    titles = set()
    for chapter in chapters:
        name, page, folio = chapter["chapter"], chapter.get("page"), chapter.get("folio")
        title = _normalize(spec.entries[name])
        if type(page) is not int or not 1 <= page <= page_count or not isinstance(folio, str):
            raise TocReviewError(f"Не удалось определить фактическую страницу и фолио главы {name}.")
        folio = _normalize(folio)
        if not folio or " " in folio:
            raise TocReviewError(f"Для оглавления главы {name} нужен печатный номер без пробелов.")
        if not title or title in titles:
            raise TocReviewError(f"Заголовок главы {name} в настройках оглавления пуст или неоднозначен.")
        titles.add(title)
        entries.append((name, title, page, folio))
    return entries


def check_toc(spec, chapters: list[dict], page_count: int, read_text: Callable[[int], str],
              read_links: Callable[[], str]) -> tuple[str, str, dict]:
    """Check single-line TOC titles, printed folios and same-document destinations."""
    expected = _validate_positions(spec, chapters, page_count)
    printed = [(page, line_number, _normalize(line)) for page in spec.pages
               for line_number, line in enumerate(read_text(page).splitlines(), 1)]
    links_by_page = _link_rows(read_links(), spec.pages)

    entries = []
    last_position = (0, 0)
    for chapter, title, page, folio in expected:
        matching = [(toc_page, line, printed_folio) for toc_page, line, body in printed
                    if (printed_folio := _folio_in_row(body, title)) is not None]
        toc_page = printed_folio = None
        destinations = ()
        issues = []
        if len(matching) != 1:
            issues.append("ambiguous_entry" if matching else "missing_entry")
        else:
            toc_page, line, printed_folio = matching[0]
            position = (toc_page, line)
            if position <= last_position:
                issues.append("entry_order")
            last_position = max(position, last_position)
            if printed_folio != folio:
                issues.append("printed_folio")

            link_rows = links_by_page[toc_page]
            matching_links = [row for row in link_rows if _folio_in_row(row.text, title) == printed_folio]
            if len(matching_links) == 1:
                destinations = matching_links[0].links
            elif any(row.links for row in link_rows):
                issues.append("unresolved_link_row")
            if destinations and destinations != (page,):
                issues.append("link_destination")
            if not destinations and spec.links == "required" and "unresolved_link_row" not in issues:
                issues.append("missing_link")
        entries.append({
            "chapter": chapter, "title": title, "toc_page": toc_page, "chapter_page": page,
            "expected_folio": folio, "printed_folio": printed_folio,
            "link_destinations": list(destinations), "issues": issues,
        })

    errors = [entry for entry in entries if entry["issues"]]
    linked_entries = sum(bool(entry["link_destinations"]) for entry in entries)
    details = {"pages": list(spec.pages), "links": spec.links, "checked_entries": len(entries),
               "linked_entries": linked_entries, "errors_count": len(errors), "entries": entries}
    if not errors:
        summary = f"Сверено строк оглавления — {len(entries)}. Из них с внутренними ссылками — {linked_entries}."
        return "pass", summary, details
    examples = []
    for entry in errors[:5]:
        labels = ", ".join(ISSUE_LABELS[issue] for issue in entry["issues"])
        examples.append(f"«{entry['title']}» ({labels})")
    summary = f"Ошибки в оглавлении. Строк с расхождениями — {len(errors)}. {', '.join(examples)}."
    return "fail", summary, details
