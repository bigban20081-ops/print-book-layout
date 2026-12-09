#!/usr/bin/env python3
"""Preview physical PDF pages or export HTML for browser reading."""

import argparse
import hashlib
from html import escape, unescape
from html.parser import HTMLParser
import re
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

if __name__ == "__main__" and sys.version_info < (3, 10):
    raise SystemExit("Для HTML-просмотра нужен Python 3.10 или новее.")

from book_manifest import ManifestError, load_manifest, verify_dependencies, verify_files
from pdf_preview_info import pdf_preview_rows
from pdf_render import CheckError, RENDER_DPI, pdf_page_count, render_page_images, run, sha256


THEMES = {"literary": "Классическая проза", "field-guide": "Практическое руководство",
          "scholarly": "Академическое издание", "children": "Детская книга",
          "illustrated": "Иллюстрированное эссе"}
ASSETS = Path(__file__).resolve().parents[1] / "assets" / "web-preview"
DETAILS_CSS = ASSETS / "layout-details.css"
READING_DETAILS = {
    "font": "Гарнитуры основного текста по порядку",
    "size": "Кегль основного текста",
    "leading": "Межстрочный интервал",
    "heading": "Заголовок главы",
    "paragraph": "Абзацный отступ и интервал после",
    "margins": "Поля листа",
    "leaf": "Обычный лист в браузере",
    "measure": "Ширина текстовой колонки",
    "count": "Листов в HTML",
    "scale": "Масштаб просмотра",
}


class PreviewError(ValueError):
    """The approved book could not be exported as a browser preview."""


class DocumentTitle(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = []
        self.in_head = False
        self.in_title = False
        self.has_heading = False
        self.has_main = False

    def handle_starttag(self, tag, attrs):
        if tag == "head":
            self.in_head = True
        elif tag == "title" and self.in_head:
            self.in_title = True
        elif tag == "h1":
            self.has_heading = True
        elif tag == "main":
            self.has_main = True

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
        elif tag == "head":
            self.in_head = False

    def handle_data(self, data):
        if self.in_title:
            self.title.append(data)


def add_title(body, metadata):
    title = " ".join("".join(metadata.title).split())
    if not title or metadata.has_heading:
        return body
    masthead = f'<header class="book-header"><h1 class="book-title">{escape(title)}</h1></header>'
    before_chapters = re.split(r"<(?:nav|h[1-6])\b", body, maxsplit=1, flags=re.IGNORECASE)[0]
    for paragraph in re.finditer(r"<p\b[^>]*>([^<]*)</p>", before_chapters, flags=re.IGNORECASE):
        if " ".join(unescape(paragraph[1]).split()) == title:
            return body[:paragraph.start()] + masthead + body[paragraph.end():]
    return masthead + body


def details_panel(rows, *, live=False):
    items = []
    for label, value in rows:
        detail = f'<dd data-layout="{escape(value)}">—</dd>' if live else f'<dd>{escape(value)}</dd>'
        items.append(f"<div><dt>{escape(label)}</dt>{detail}</div>")
    return ('<details class="layout-details"><summary>Параметры макета</summary><dl>'
            + "".join(items) + '</dl></details>')


def style_preview(rendered, theme, binding):
    head, end_head, rest = rendered.partition("</head>")
    body_start = re.search(r"<body\b[^>]*>", rest, flags=re.IGNORECASE)
    if not end_head or body_start is None:
        raise PreviewError("Typst вернул HTML без ожидаемых head и body.")
    body, end_body, tail = rest[body_start.end():].rpartition("</body>")
    if not end_body:
        raise PreviewError("Typst вернул незакрытый body.")
    metadata = DocumentTitle()
    metadata.feed(rendered)
    metadata.close()
    head, count = re.subn(r"<html\b", f'<html data-book-theme="{theme}" data-book-view="single"',
                          head, count=1, flags=re.IGNORECASE)
    if count != 1:
        raise PreviewError("Typst вернул HTML без корневого элемента.")

    options = "".join(f'<option value="{key}"{" selected" if key == theme else ""}>{name}</option>'
                      for key, name in THEMES.items())
    controls = (
        '<aside class="theme-bar" aria-label="Настройки чтения">'
        '<div class="book-control book-theme-control"><label for="book-theme">Оформление</label>'
        f'<div class="theme-select"><select id="book-theme">{options}</select></div></div>'
        '<fieldset class="book-control book-view-control" id="book-view">'
        '<legend>Вид</legend><div class="book-view-options">'
        '<label><input type="radio" name="book-view" value="single" checked><span>Страница</span></label>'
        '<label><input type="radio" name="book-view" value="spread"><span>Разворот</span></label>'
        '</div></fieldset>'
        + details_panel(((label, key) for key, label in READING_DETAILS.items()), live=True)
        + '</aside>'
    )
    pagination = (ASSETS / "paginate.js").read_text(encoding="utf-8")
    css = (ASSETS / "themes.css").read_text(encoding="utf-8") + DETAILS_CSS.read_text(encoding="utf-8")
    license_text = (ASSETS / "LICENSE.frontend-textbooks").read_text(encoding="utf-8")
    attribution = f'/* Earlier theme work used Frontend Textbooks.\n{license_text.rstrip()}\n*/\n'
    wrapper = "div" if metadata.has_main else "main"
    book = (f'<div class="book-frame"><{wrapper} class="book" data-binding="{binding}">'
            f'{add_title(body, metadata)}</{wrapper}></div>')
    return (head + f'<style>{attribution}{css}</style>' + end_head + rest[:body_start.end()]
            + controls + book + f"<script>{pagination}</script>" + end_body + tail)


def export_preview(manifest_path, output, theme):
    if output.exists() or output.is_symlink():
        raise PreviewError(f"Каталог результата уже существует: {output}. Укажи новый каталог.")
    manifest_path = manifest_path.absolute()
    source_manifest = hashlib.sha256(manifest_path.read_bytes()).digest()
    manifest = load_manifest(manifest_path)
    verify_files(manifest)

    with TemporaryDirectory(prefix="print-book-html-") as temporary:
        scratch = Path(temporary)
        raw, deps = scratch / "book.html", scratch / "dependencies.json"
        try:
            result = subprocess.run(
                ["typst", "compile", "--root", str(manifest.root), "--features", "html",
                 "--format", "html", "--deps", str(deps), "--deps-format", "json", str(manifest.entry), str(raw)],
                cwd=manifest.root, capture_output=True, encoding="utf-8", errors="replace", check=False,
            )
        except FileNotFoundError:
            raise PreviewError("Команда typst не найдена в PATH. См. references/setup.md.") from None
        diagnostics = result.stderr.strip()
        if result.returncode:
            raise PreviewError(f"Typst не смог экспортировать HTML (код {result.returncode}).\n{diagnostics}")
        verify_dependencies(manifest, deps, manifest.root)
        if hashlib.sha256(manifest_path.read_bytes()).digest() != source_manifest:
            raise PreviewError("Манифест изменился во время экспорта. Запусти его заново.")
        verify_files(manifest)
        binding = (manifest.print_spec.binding if manifest.print_spec else None) or "left"
        rendered = style_preview(raw.read_text(encoding="utf-8"), theme, binding)

    output.mkdir(parents=True, exist_ok=False)
    index = output / "index.html"
    index.write_text(rendered, encoding="utf-8")
    if diagnostics:
        print(diagnostics, file=sys.stderr)
    return index


def export_print_preview(pdf, output):
    if output.exists() or output.is_symlink():
        raise PreviewError(f"Каталог результата уже существует: {output}. Укажи новый каталог.")
    if not pdf.is_file():
        raise PreviewError(f"Не найден печатный PDF: {pdf}")
    digest = sha256(pdf)

    with TemporaryDirectory(prefix="print-book-pages-") as temporary:
        scratch = Path(temporary)
        snapshot = scratch / "book.pdf"
        shutil.copyfile(pdf, snapshot)
        if sha256(snapshot) != digest:
            raise PreviewError("PDF изменился во время копирования. Запусти просмотр заново.")
        info = run("pdfinfo", str(snapshot)).stdout
        count = pdf_page_count(info)
        images, invalid = render_page_images(snapshot, scratch / "pages")
        if invalid or [number for number, _, _ in images] != list(range(1, count + 1)):
            raise PreviewError(f"Неполный или повреждённый рендер PDF. Страниц в оригинале: {count}.")

        title_match = re.search(r"^Title:[ \t]*(.+)$", info, re.MULTILINE)
        title = escape(title_match[1].strip() if title_match else "Печатный макет")
        css = (ASSETS / "pages.css").read_text(encoding="utf-8") + DETAILS_CSS.read_text(encoding="utf-8")
        parameters = details_panel([
            ("Физических страниц", str(count)),
            *pdf_preview_rows(snapshot, info, count),
            ("Растровый просмотр", f"{RENDER_DPI} DPI"),
            ("SHA-256 файла", digest),
        ])
        pages = []
        widest = max(width for _, _, (width, _) in images)
        for number, image, (width, height) in images:
            url = f"pages/{image.name}"
            label = f"Страница PDF {number} из {count}"
            loading = "eager" if number == 1 else "lazy"
            pages.append(
                f'<figure id="page-{number}" style="width: {width / widest:.6%}">'
                f'<a href="book.pdf#page={number}">'
                f'<img src="{url}" width="{width}" height="{height}" loading="{loading}" alt="{label}"></a>'
                f'<figcaption>{label}</figcaption></figure>'
            )
        document = "\n".join([
            '<!doctype html>', '<html lang="ru"><head><meta charset="utf-8">',
            '<meta name="viewport" content="width=device-width, initial-scale=1">',
            f'<meta name="pdf-sha256" content="{digest}">',
            f'<title>{title} — печатные страницы</title><style>{css}</style></head>',
            f'<body><header class="print-header"><h1>{title}</h1>',
            '<p><a href="book.pdf">Открыть PDF</a></p>', parameters, '</header>',
            f'<main class="print-pages" style="max-width: {widest}px" aria-label="Страницы печатного макета">',
            *pages,
            '</main></body></html>', '',
        ])
        output.mkdir(parents=True, exist_ok=False)
        shutil.move(snapshot, output / snapshot.name)
        shutil.move(scratch / "pages", output / "pages")
        index = output / "index.html"
        index.write_text(document, encoding="utf-8")
    return index


def main():
    parser = argparse.ArgumentParser(description="Показать печатные страницы PDF или собрать HTML для чтения.")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--pdf", type=Path, help="готовый PDF для постраничного просмотра")
    source.add_argument("--manifest", type=Path, help="манифест утверждённых входов Typst для режима чтения")
    parser.add_argument("--output-dir", required=True, type=Path, help="новый каталог для index.html")
    parser.add_argument("--theme", choices=THEMES, help="оформление при чтении из манифеста")
    args = parser.parse_args()
    if args.pdf is not None and args.theme is not None:
        parser.error("--theme задаёт оформление читательского HTML из --manifest")
    try:
        output = args.output_dir.absolute()
        if args.pdf is not None:
            index = export_print_preview(args.pdf.absolute(), output)
        else:
            index = export_preview(args.manifest, output, args.theme or "literary")
    except (PreviewError, CheckError, ManifestError, OSError, UnicodeError) as error:
        print(f"Не удалось собрать HTML. {error}", file=sys.stderr)
        return 1
    print(f"Готов HTML-просмотр — {index}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
