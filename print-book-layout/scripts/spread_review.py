"""Write an offline review of rendered book spreads."""

import filecmp
from html import escape
from pathlib import Path
import re


PAGE_NAME = re.compile(r"page-([0-9]+)\.png")
Spread = tuple[int | None, int | None]

STYLES = """
:root { color-scheme: light; font-family: system-ui, sans-serif; color: #233040; background: #eef1f4; }
* { box-sizing: border-box; }
body { max-width: 100rem; margin: auto; padding: 1.25rem; }
h1, h2, h3 { line-height: 1.2; }
h1 { margin-top: 0; }
h3 { margin-top: 0; font-size: 1rem; }
a { color: #205a87; }
.gallery, .versions { display: grid; gap: 1rem; }
.gallery { grid-template-columns: repeat(auto-fit, minmax(min(100%, 22rem), 1fr)); }
.versions { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.card { background: white; border: 1px solid #cbd4df; border-radius: .4rem; padding: .8rem; }
.pair { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: .3rem; align-items: start; }
.pair figure { margin: 0; min-width: 0; }
.pair img { width: 100%; height: auto; display: block; border: 1px solid #cbd4df; }
figcaption, .missing { font-size: .85rem; text-align: center; padding: .2rem; }
.missing { min-height: 4rem; background: #eef1f4; align-content: center; }
.comparison { margin: 1rem 0; }
@media (max-width: 44rem) { .versions { grid-template-columns: minmax(0, 1fr); } }
"""


class SpreadReviewError(ValueError):
    """The page renders cannot be mapped to the reported physical pages."""


def _render_paths(directory: Path, count: int) -> dict[int, Path]:
    renders = {}
    for path in directory.glob("page-*.png"):
        match = PAGE_NAME.fullmatch(path.name)
        if match is None or not path.is_file():
            raise SpreadReviewError(f"Не удалось сопоставить рендер со страницей: {path.name}.")
        page = int(match[1])
        if page in renders:
            raise SpreadReviewError(f"Несколько рендеров для физической страницы {page} в {directory}.")
        renders[page] = path
    if renders.keys() != set(range(1, count + 1)):
        raise SpreadReviewError(f"В {directory} нужен один рендер на каждую из {count} физических страниц.")
    return renders


def _spreads(count: int, binding: str) -> list[Spread]:
    pairs = [(None, 1)]
    pairs.extend((page, page + 1 if page < count else None) for page in range(2, count + 1, 2))
    return [(right, left) for left, right in pairs] if binding == "right" else pairs


def _spread_title(spread: Spread) -> str:
    pages = sorted(page for page in spread if page is not None)
    if len(pages) == 1:
        return f"Страница {pages[0]}"
    return f"Страницы {pages[0]}–{pages[1]}"


def _spread_gallery(spread: Spread, renders: dict[int, Path], output: Path) -> str:
    cells = []
    for page in spread:
        if page is None:
            cells.append('<div aria-hidden="true"></div>')
        elif page not in renders:
            cells.append(f'<div class="missing">Страницы {page} нет</div>')
        else:
            url = escape(renders[page].relative_to(output).as_posix(), quote=True)
            cells.append(
                f'<figure><a href="{url}"><img loading="lazy" src="{url}" alt="Страница {page}"></a>'
                f'<figcaption>{page}</figcaption></figure>'
            )
    return '<div class="pair">' + "".join(cells) + "</div>"


def write_spread_review(output: Path, pages: int, previous_pages: int | None = None,
                        binding: str = "left") -> dict:
    """Use Poppler renders of both PDFs at the same DPI and compare their PNG bytes."""
    if pages < 1 or (previous_pages is not None and previous_pages < 1):
        raise SpreadReviewError("В каждом PDF для обзора должна быть хотя бы одна страница.")
    if binding not in ("left", "right"):
        raise SpreadReviewError("Для обзора разворотов допустимы переплёт слева или справа.")

    current = _render_paths(output / "pages", pages)
    current_spreads = _spreads(pages, binding)
    sections = []
    changed_pages = None
    changed_spreads = None
    if previous_pages is not None:
        previous = _render_paths(output / "previous" / "pages", previous_pages)
        count = max(pages, previous_pages)
        changed_pages = [
            page for page in range(1, count + 1)
            if page not in current or page not in previous or not filecmp.cmp(current[page], previous[page], shallow=False)
        ]
        changed_set = set(changed_pages)
        changed_spreads = []
        sections.extend([
            '<section aria-labelledby="comparison"><h2 id="comparison">Сравнение с предыдущей версией</h2>',
            '<p>Рендеры сопоставлены по физическим номерам страниц. '
            'После вставки или удаления полосы могут измениться последующие позиции.</p>',
        ])
        for spread in _spreads(count, binding):
            if changed_set.isdisjoint(spread):
                continue
            changed_spreads.append(sorted(page for page in spread if page is not None))
            sections.append(
                f'<article class="card comparison"><h3>{_spread_title(spread)}</h3><div class="versions">'
                f'<section><h4>До</h4>{_spread_gallery(spread, previous, output)}</section>'
                f'<section><h4>После</h4>{_spread_gallery(spread, current, output)}</section></div></article>'
            )
        if not changed_spreads:
            sections.append('<p>Рендеры страниц совпадают.</p>')
        sections.append('</section>')

    sections.append('<section aria-labelledby="current"><h2 id="current">Текущая версия</h2><div class="gallery">')
    for spread in current_spreads:
        sections.append(
            f'<article class="card"><h3>{_spread_title(spread)}</h3>{_spread_gallery(spread, current, output)}</article>'
        )
    sections.append('</div></section>')
    html = "\n".join([
        '<!doctype html>', '<html lang="ru"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        '<title>Обзор разворотов</title>', f'<style>{STYLES}</style></head>',
        '<body><main><h1>Обзор разворотов</h1>',
        '<p>Нажмите на страницу, чтобы открыть полный рендер.</p>',
        *sections, '</main></body></html>', '',
    ])
    (output / "spreads.html").write_text(html, encoding="utf-8")
    return {
        "file": "spreads.html", "spreads": len(current_spreads), "binding": binding,
        "previous_pages": previous_pages, "changed_pages": changed_pages, "changed_spreads": changed_spreads,
    }
