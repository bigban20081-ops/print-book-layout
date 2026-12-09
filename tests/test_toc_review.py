import hashlib
import html
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest


SKILL = Path(__file__).resolve().parents[1] / "print-book-layout"
sys.path.insert(0, str(SKILL / "scripts"))
from toc_review import TocReviewError, check_toc


def xml_row(top, text, destination=None, *, left=50):
    body = html.escape(text)
    if destination is not None:
        body = f'<a href="{html.escape(destination)}">{body}</a>'
    return f'<text top="{top}" left="{left}">{body}</text>'


def xml_page(number, *rows):
    return f'<page number="{number}">{"".join(rows)}</page>'


class TocReviewTests(unittest.TestCase):
    first = "chapters/first.typ"
    second = "chapters/second.typ"
    titles = {first: "Письмо с пристани", second: "Вторая запись"}
    chapters = [{"chapter": first, "page": 3, "folio": "1"},
                {"chapter": second, "page": 4, "folio": "II"}]

    def review(self, text, xml, *, links="if_present", pages=(2,)):
        spec = SimpleNamespace(pages=pages, entries=self.titles, links=links)
        return check_toc(spec, self.chapters, 4, text.__getitem__, lambda: f"<pdf2xml>{xml}</pdf2xml>")

    def test_printed_folios_and_link_targets(self):
        xml = xml_page(2, xml_row(25, "Письмо с пристани . . 1", "book.html#3"),
                       xml_row(42, "Вторая запись…Ⅱ", "book.html#4"))
        text = {2: "Содержание\n  Письмо с пристани . . \u20601\nВторая запись…Ⅱ\n\f"}
        status, _, details = self.review(text, xml, links="required")
        self.assertEqual(status, "pass")
        self.assertEqual(details["errors_count"], 0)
        self.assertEqual([row["link_destinations"] for row in details["entries"]], [[3], [4]])
        self.assertEqual([row["printed_folio"] for row in details["entries"]], ["1", "II"])

    def test_stale_printed_folio_and_incorrect_destination_are_separate(self):
        xml = xml_page(2, xml_row(25, "Письмо с пристани ... 9", "book.html#3"),
                       xml_row(42, "Вторая запись ... II", "book.html#3"))
        text = {2: "Письмо с пристани ... 9\nВторая запись ... II"}
        status, _, details = self.review(text, xml)
        self.assertEqual(status, "fail")
        self.assertEqual([row["issues"] for row in details["entries"]], [["printed_folio"], ["link_destination"]])

    def test_unlinked_printed_entries_can_pass_or_be_required(self):
        xml = xml_page(2, xml_row(25, "Письмо с пристани ... 1"), xml_row(42, "Вторая запись ... II"),
                       xml_row(60, "Сайт", "https://example.test/a.html#3"))
        text = {2: "Письмо с пристани ... 1\nВторая запись ... II"}
        self.assertEqual(self.review(text, xml)[0], "pass")
        status, _, details = self.review(text, xml, links="required")
        self.assertEqual(status, "fail")
        self.assertEqual([row["issues"] for row in details["entries"]], [["missing_link"], ["missing_link"]])

    def test_plain_title_and_linked_folio_are_combined(self):
        xml = xml_page(2, xml_row(25, "Письмо с пристани"), xml_row(26, "1", "book.html#3", left=400),
                       xml_row(42, "Вторая запись", "book.html#4"), xml_row(42, "II", left=405))
        text = {2: "Письмо с пристани                   1\nВторая запись                       II"}
        self.assertEqual(self.review(text, xml, links="required")[0], "pass")

    def test_duplicated_and_reordered_printed_entries_fail(self):
        xml = xml_page(2, xml_row(25, "Вторая запись ... II"), xml_row(42, "Письмо с пристани ... 1"))
        text = {2: "Вторая запись ... II\nПисьмо с пристани ... 1"}
        status, _, details = self.review(text, xml)
        self.assertEqual(status, "fail")
        self.assertEqual(details["entries"][1]["issues"], ["entry_order"])
        text[2] += "\nПисьмо с пристани ... 1"
        status, _, details = self.review(text, xml)
        self.assertEqual(status, "fail")
        self.assertEqual(details["entries"][0]["issues"], ["ambiguous_entry"])

    def test_incomplete_link_report_is_an_error(self):
        with self.assertRaisesRegex(TocReviewError, "нет всех страниц"):
            self.review({2: ""}, xml_page(3))

    @unittest.skipUnless(all(shutil.which(command) for command in ("typst", "pdftotext", "pdftohtml")),
                         "needs Typst and Poppler")
    def test_real_typst_outline_with_restarted_folio(self):
        source = (
            '#set document(date: none)\n#outline(title: [Содержание], depth: 1)\n'
            '#pagebreak()\n#set page(numbering: "1")\n#counter(page).update(1)\n'
            '= Письмо с пристани\nПервый абзац.\n#pagebreak()\n= Вторая запись\nВторой абзац.\n'
        )
        with tempfile.TemporaryDirectory() as temporary:
            entry = Path(temporary) / "sample.typ"
            pdf = entry.with_suffix(".pdf")
            entry.write_text(source, encoding="utf-8")
            subprocess.run(["typst", "compile", entry, pdf], check=True, capture_output=True, timeout=30)
            spec = SimpleNamespace(pages=(1,), entries=self.titles, links="required")
            chapters = [{"chapter": self.first, "page": 2, "folio": "1"},
                        {"chapter": self.second, "page": 3, "folio": "2"}]

            def read_text(page):
                return subprocess.check_output(
                    ["pdftotext", "-layout", "-f", str(page), "-l", str(page), pdf, "-"],
                    encoding="utf-8", timeout=30,
                )

            def read_links():
                return subprocess.check_output(
                    ["pdftohtml", "-q", "-xml", "-i", "-zoom", "1", "-stdout", pdf],
                    encoding="utf-8", timeout=30,
                )

            status, _, details = check_toc(spec, chapters, 3, read_text, read_links)
        self.assertEqual(status, "pass")
        self.assertEqual([row["link_destinations"] for row in details["entries"]], [[2], [3]])


@unittest.skipUnless(all(shutil.which(command) for command in (
    "typst", "pdfinfo", "pdffonts", "pdfimages", "pdftoppm", "pdftotext", "pdftohtml", "tesseract",
)), "needs Typst, Poppler and Tesseract")
class TocBuildIntegrationTests(unittest.TestCase):
    def test_toc_errors_block_a_book_with_the_current_pdf_hash(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            shutil.copytree(SKILL / "assets/typst-starter", project, dirs_exist_ok=True)
            config = project / "book.json"
            entry = project / "book.typ"
            front = project / "front-matter.typ"
            reference = project / "reference.pdf"
            receipt = project / "approved.md"
            book = json.loads(config.read_text(encoding="utf-8"))
            first, second = book["chapters"]
            book["toc"] = {"pages": [2], "entries": {first: "Пустой причал", second: "Вторая запись"},
                           "links": "required"}
            book["reviews"] = [{"name": "Тестовая приёмка", "scope": "pdf", "status": "pass",
                                "path": receipt.name}]
            entry.write_text('#set document(date: none)\n' + entry.read_text(encoding="utf-8"), encoding="utf-8")
            original_front = front.read_text(encoding="utf-8")
            original_outline = "#outline(title: [Содержание], depth: 1)"
            self.assertIn(original_outline, original_front)

            for case, wrong_folio, wrong_link in (
                ("valid", False, False), ("wrong-folio", True, False), ("wrong-link", False, True),
            ):
                with self.subTest(case=case):
                    variant = original_front
                    if wrong_folio or wrong_link:
                        folio = "9" if wrong_folio else "1"
                        target = 1 if wrong_link else 0
                        manual_outline = (
                            "#context {\n"
                            "  let starts = query(<book-chapter>)\n"
                            f"  link(starts.at({target}).location())[Пустой причал . . . {folio}]\n"
                            "  parbreak()\n"
                            "  link(starts.at(1).location())[Вторая запись . . . 2]\n"
                            "}"
                        )
                        variant = variant.replace(original_outline, manual_outline)
                    front.write_text(variant, encoding="utf-8")
                    for row in book["files"]:
                        if row["path"] in (entry.name, front.name):
                            row["sha256"] = hashlib.sha256((project / row["path"]).read_bytes()).hexdigest()
                    subprocess.run(["typst", "compile", "--root", project, entry, reference], check=True,
                                   capture_output=True, timeout=30)
                    digest = hashlib.sha256(reference.read_bytes()).hexdigest()
                    receipt.write_text(f"PDF-SHA-256 = {digest}\n", encoding="utf-8")
                    config.write_text(json.dumps(book, ensure_ascii=False), encoding="utf-8")
                    output = project / case
                    process = subprocess.run(
                        [sys.executable, SKILL / "scripts/build-book.py", "--manifest", config, "--output-dir", output],
                        encoding="utf-8", capture_output=True, timeout=30,
                    )
                    report_path = output / "report.json"
                    self.assertTrue(report_path.is_file(), process.stdout + process.stderr)
                    report = json.loads(report_path.read_text(encoding="utf-8"))
                    self.assertEqual(report["pdf_sha256"], digest, report)
                    self.assertEqual(hashlib.sha256((output / "book.pdf").read_bytes()).hexdigest(), digest)
                    checks = report["checks"]
                    self.assertEqual(checks["chapter_text"]["status"], "pass", report)
                    statuses = {name for name, check in checks.items() if check["status"] == "fail"}
                    rows = checks["toc"]["details"]["entries"]
                    self.assertEqual([row["chapter_page"] for row in rows], [3, 4], report)
                    self.assertEqual([row["expected_folio"] for row in rows], ["1", "2"], report)
                    self.assertEqual([row["printed_folio"] for row in rows], ["9" if wrong_folio else "1", "2"], report)
                    self.assertEqual([row["link_destinations"] for row in rows], [[4] if wrong_link else [3], [4]], report)
                    if wrong_folio or wrong_link:
                        self.assertEqual(process.returncode, 1, report)
                        self.assertEqual(statuses, {"toc", "pdf_acceptance"}, report)
                        self.assertEqual(rows[0]["issues"], ["printed_folio" if wrong_folio else "link_destination"])
                        self.assertEqual(report["reviews"][0]["declared_status"], "pass")
                    else:
                        self.assertEqual(process.returncode, 0, report)
                        self.assertEqual(statuses, set(), report)
                        self.assertEqual(checks["toc"]["status"], "pass", report)
                        self.assertEqual(checks["pdf_acceptance"]["status"], "pass", report)


if __name__ == "__main__":
    unittest.main()
