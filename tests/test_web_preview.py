import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest


SKILL = Path(__file__).resolve().parents[1] / "print-book-layout"
RUNNER = SKILL / "scripts/build-html.py"


@unittest.skipUnless(
    all(shutil.which(tool) for tool in ("typst", "pdfinfo", "pdftoppm")),
    "requires Typst and Poppler",
)
class PrintPreviewTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.directory = Path(scratch.name)
        self.pdf = self.directory / "source.pdf"
        self.output = self.directory / "preview"

    def build(self):
        return subprocess.run(
            [sys.executable, str(RUNNER), "--pdf", str(self.pdf), "--output-dir", str(self.output)],
            encoding="utf-8", capture_output=True, timeout=30,
        )

    def test_previews_every_physical_page_with_the_original_pdf(self):
        source = self.directory / "book.typ"
        source.write_text(
            '#set document(title: "Печатный тест")\n'
            '#set page(width: 80mm, height: 110mm)\nПервая полоса\n#pagebreak()\nВторая полоса\n'
            '#set page(width: 120mm, height: 110mm)\nТретья полоса\n',
            encoding="utf-8",
        )
        subprocess.run(["typst", "compile", str(source), str(self.pdf)], check=True, timeout=30)
        process = self.build()
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        self.assertEqual(self.pdf.read_bytes(), (self.output / "book.pdf").read_bytes())
        document = (self.output / "index.html").read_text(encoding="utf-8")
        self.assertIn("Печатный тест", document)
        self.assertIn('<summary>Параметры макета</summary>', document)
        self.assertIn("<dt>Физических страниц</dt><dd>3</dd>", document)
        self.assertIn("<dt>Размер страницы (MediaBox)</dt>", document)
        self.assertIn("80 × 110 мм (2 стр.)", document)
        self.assertIn("120 × 110 мм (1 стр.)", document)
        if shutil.which("pdffonts"):
            self.assertRegex(document, r"<dt>Шрифты</dt><dd>[^<]+\(встроен\)")
        digest = hashlib.sha256(self.pdf.read_bytes()).hexdigest()
        self.assertIn(f'name="pdf-sha256" content="{digest}"', document)
        self.assertEqual(re.findall(r'<figure id="page-(\d+)"', document), ["1", "2", "3"])
        self.assertEqual(re.findall(r'href="book.pdf#page=(\d+)"', document), ["1", "2", "3"])

        reference = self.directory / "reference"
        subprocess.run(
            ["pdftoppm", "-r", "120", "-png", "-forcenum", str(self.pdf), str(reference)],
            check=True, timeout=30,
        )
        self.assertEqual(len(list((self.output / "pages").glob("*.png"))), 3)
        for number in range(1, 4):
            self.assertEqual(
                (self.output / "pages" / f"page-{number}.png").read_bytes(),
                reference.with_name(f"reference-{number}.png").read_bytes(),
            )

    def test_rejects_an_invalid_pdf_before_writing_preview(self):
        self.pdf.write_bytes(b"not a PDF")
        process = self.build()
        self.assertNotEqual(process.returncode, 0)
        self.assertIn("pdfinfo", process.stderr)
        self.assertFalse(self.output.exists())


@unittest.skipUnless(shutil.which("typst"), "requires Typst 0.15+")
class WebPreviewTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.project = Path(scratch.name) / "book"
        shutil.copytree(SKILL / "assets/typst-starter", self.project)
        self.manifest_path = self.project / "book.json"

    def build(self, destination, theme="literary"):
        output = self.project / destination
        process = subprocess.run(
            [sys.executable, str(RUNNER), "--manifest", str(self.manifest_path),
             "--output-dir", str(output), "--theme", theme],
            encoding="utf-8", capture_output=True, timeout=30,
        )
        return process, output

    def test_starter_exports_a_single_styled_book_with_working_toc_targets(self):
        source = self.project / "book.typ"
        original = source.read_bytes()
        pdf = self.project / "book.pdf"
        pdf.write_bytes(b"Existing PDF must be left alone.")
        for theme in ("literary", "field-guide", "scholarly", "children", "illustrated"):
            with self.subTest(theme=theme):
                process, output = self.build(theme, theme)
                self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
                self.assertEqual([path.name for path in output.iterdir()], ["index.html"])
                document = (output / "index.html").read_text(encoding="utf-8")
                self.assertIn(f'data-book-theme="{theme}"', document)
                self.assertIn('id="book-theme"', document)
                self.assertIn('data-book-view="single"', document)
                self.assertIn('id="book-view"', document)
                self.assertIn('type="radio" name="book-view" value="single" checked', document)
                self.assertIn('type="radio" name="book-view" value="spread"><span>Разворот</span>', document)
                self.assertIn('<summary>Параметры макета</summary>', document)
                self.assertIn('data-layout="font"', document)
                self.assertIn('data-layout="count"', document)
                self.assertIn("Линия отлива", document)
                self.assertIn("Пустой причал", document)
                self.assertIn("До гальки носком ботинка".lower(), document.lower())
                self.assertIn("Copyright (c) 2026 Tareq Ismail", document)
                nav = re.search(r'<nav\b[^>]*role="doc-toc"[^>]*>(.*?)</nav>', document, re.DOTALL)
                self.assertIsNotNone(nav)
                links = re.findall(r'href="#([^"]+)"', nav[1])
                self.assertEqual(len(links), 2)
                for anchor in links:
                    self.assertIn(f'id="{anchor}"', document)
        self.assertEqual(source.read_bytes(), original)
        self.assertEqual(pdf.read_bytes(), b"Existing PDF must be left alone.")

    def test_figure_and_caption_survive_as_part_of_the_html(self):
        asset = self.project / "chapters/sample.svg"
        asset.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10">'
            '<circle cx="5" cy="5" r="4" fill="blue"/></svg>', encoding="utf-8",
        )
        chapter = self.project / "chapters/notebook.typ"
        with chapter.open("a", encoding="utf-8") as source:
            source.write('\n#figure(image("sample.svg", alt: "Синий круг"), '
                         'caption: [Тестовая подпись], numbering: none)\n')
        manifest = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        for changed in (chapter, asset):
            relative = changed.relative_to(self.project).as_posix()
            manifest["files"] = [entry for entry in manifest["files"] if entry["path"] != relative]
            manifest["files"].append({
                "path": relative, "version": "test", "sha256": hashlib.sha256(changed.read_bytes()).hexdigest(),
            })
        self.manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

        process, output = self.build("with-figure")
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        document = (output / "index.html").read_text(encoding="utf-8")
        self.assertRegex(document, r'<img\b[^>]*src="data:image/[^\"]+"')
        self.assertIn('alt="Синий круг"', document)
        self.assertRegex(document, r"<figcaption\b[^>]*>\s*Тестовая подпись\s*</figcaption>")

    def test_rejects_changed_approved_sources(self):
        chapter = self.project / "chapters/notebook.typ"
        with chapter.open("a", encoding="utf-8") as source:
            source.write("\nНепроверенный абзац.\n")
        process, output = self.build("changed-input")
        self.assertNotEqual(process.returncode, 0, process.stdout + process.stderr)
        self.assertIn("SHA-256", process.stdout + process.stderr)
        self.assertFalse((output / "index.html").exists())

    def test_existing_preview_stays_intact(self):
        output = self.project / "published-preview"
        output.mkdir()
        index = output / "index.html"
        index.write_text("existing preview", encoding="utf-8")
        process, _ = self.build(output.name)
        self.assertNotEqual(process.returncode, 0, process.stdout + process.stderr)
        self.assertEqual(index.read_text(encoding="utf-8"), "existing preview")


if __name__ == "__main__":
    unittest.main()
