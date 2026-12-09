import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


SKILL = Path(__file__).resolve().parents[1] / "print-book-layout"
RUNNER = SKILL / "scripts/build-book.py"
TOOLS = ("typst", "pdfinfo", "pdffonts", "pdfimages", "pdftoppm", "pdftotext", "tesseract")
VECTOR = '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><rect width="10" height="10" fill="blue"/></svg>'


@unittest.skipUnless(all(shutil.which(tool) for tool in TOOLS), "requires Typst 0.15+, Poppler and Tesseract")
class ManifestBuildTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.project = Path(temp.name) / "book"
        shutil.copytree(SKILL / "assets/typst-starter", self.project)
        self.config = self.project / "book.json"
        self.manifest = json.loads(self.config.read_text(encoding="utf-8"))
        self.asset = self.project / "chapters/figure.svg"
        self.asset.write_text(VECTOR, encoding="utf-8")
        chapter = self.project / "chapters/pier.typ"
        with chapter.open("a", encoding="utf-8") as file:
            file.write('\n#image("figure.svg", width: 10mm)\n')
        self.pin(chapter)
        self.pin(self.asset)

    def pin(self, path):
        relative = path.relative_to(self.project).as_posix()
        self.manifest["files"] = [row for row in self.manifest["files"] if row["path"] != relative]
        self.manifest["files"].append({
            "path": relative,
            "version": "test-version",
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        })
        self.write_manifest()

    def write_manifest(self):
        self.config.write_text(json.dumps(self.manifest, ensure_ascii=False), encoding="utf-8")

    def build(self, output_name, *, source=None):
        output = self.project / output_name
        inputs = ["--manifest", str(self.config)] if source is None else [
            str(source), "--trim-mm", "145", "210",
        ]
        process = subprocess.run(
            [sys.executable, str(RUNNER), *inputs, "--output-dir", str(output)],
            text=True,
            capture_output=True,
            timeout=30,
        )
        report_path = output / "report.json"
        self.assertTrue(report_path.is_file(), process.stdout + process.stderr)
        return process, output, json.loads(report_path.read_text(encoding="utf-8"))

    def assert_rejected(self, check):
        process, output, report = self.build("failed")
        self.assertNotEqual(process.returncode, 0)
        self.assertEqual(report["checks"][check]["status"], "fail")
        self.assertFalse((output / "book.pdf").exists())

    def test_hash_rejects_replaced_illustration(self):
        process, output, report = self.build("baseline")
        self.assertEqual(process.returncode, 0, report)
        self.assertTrue((output / "book.pdf").exists())
        self.asset.write_text(VECTOR.replace("blue", "red"), encoding="utf-8")
        self.assert_rejected("files_before")

    def test_dependencies_reject_unregistered_illustration(self):
        candidate = self.asset.with_name("candidate.svg")
        shutil.copyfile(self.asset, candidate)
        chapter = self.project / "chapters/pier.typ"
        chapter.write_text(chapter.read_text(encoding="utf-8").replace("figure.svg", candidate.name), encoding="utf-8")
        self.pin(chapter)
        self.assert_rejected("dependencies")

    def test_chapter_order_rejects_repinning_a_reordered_entry(self):
        entry = self.project / "book.typ"
        first, second = self.manifest["chapters"]
        text = entry.read_text(encoding="utf-8")
        text = text.replace(first, "temp-chapter.typ").replace(second, first).replace("temp-chapter.typ", second)
        entry.write_text(text, encoding="utf-8")
        self.pin(entry)
        self.assert_rejected("chapter_order")

    def test_pdf_acceptance_requires_a_matching_hash_in_the_review(self):
        entry = self.project / "book.typ"
        entry.write_text(
            "#set document(date: none)\n" + entry.read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        self.pin(entry)
        process, output, report = self.build("baseline")
        self.assertEqual(process.returncode, 0, report)
        digest = hashlib.sha256((output / "book.pdf").read_bytes()).hexdigest()
        self.assertEqual(report["pdf_sha256"], digest)

        review = self.project / "review.md"
        line = f"PDF-SHA-256 = {digest}\n"
        review.write_text(f"# Приёмка PDF\n\n{line}", encoding="utf-8")
        self.manifest["reviews"] = [{
            "name": "Визуальная приёмка",
            "scope": "pdf",
            "status": "pass",
            "path": "review.md",
        }]
        self.write_manifest()

        process, _, report = self.build("approved")
        self.assertEqual(process.returncode, 0, report)
        self.assertEqual(report["checks"]["pdf_acceptance"]["status"], "pass")
        self.assertEqual(report["reviews"][0]["status"], "pass")

        self.assertNotEqual(digest, "0" * 64)
        invalid_records = {
            "wrong_hash": f"PDF-SHA-256 = {'0' * 64}\n",
            "missing_hash": "",
            "duplicate_hash": line * 2,
        }
        for case, record in invalid_records.items():
            with self.subTest(case=case):
                review.write_text(f"# Приёмка PDF\n\n{record}", encoding="utf-8")
                process, output, report = self.build(case)
                self.assertEqual(process.returncode, 1, report)
                self.assertEqual(report["status"], "fail")
                self.assertEqual(report["checks"]["pdf_acceptance"]["status"], "fail")
                self.assertEqual(report["reviews"][0]["status"], "fail")
                self.assertEqual(hashlib.sha256((output / "book.pdf").read_bytes()).hexdigest(), digest)

    def test_blank_page_blocks_pdf_acceptance_with_matching_hash(self):
        entry = self.project / "four-pages.typ"
        entry.write_text(
            '#set document(date: none)\n'
            '#set page(width: 145mm, height: 210mm)\n'
            'First page with text.\n'
            '#pagebreak()\n'
            '#pagebreak()\n'
            '#rect(width: 30mm, height: 30mm, fill: blue)\n'
            '#page(fill: yellow)[]\n',
            encoding="utf-8",
        )
        process, output, report = self.build("blank-proof", source=entry)
        self.assertEqual(process.returncode, 1, report)
        self.assertEqual(report["status"], "fail")
        self.assertEqual(report["checks"]["blank_pages"]["status"], "fail")
        self.assertEqual(report["checks"]["blank_pages"]["details"]["pages"], [2, 4])
        self.assertEqual(report["checks"]["blank_pages"]["details"]["checked_pages"], 4)
        digest = hashlib.sha256((output / "book.pdf").read_bytes()).hexdigest()

        review = self.project / "review.md"
        review.write_text(f"# Приёмка PDF\n\nPDF-SHA-256 = {digest}\n", encoding="utf-8")
        self.manifest.update(
            entry=entry.name,
            chapters=[],
            files=[],
            expected_pages=4,
            reviews=[{
                "name": "Визуальная приёмка",
                "scope": "pdf",
                "status": "pass",
                "path": "review.md",
            }],
        )
        self.pin(entry)

        process, output, report = self.build("blank-approval")
        self.assertEqual(process.returncode, 1, report)
        self.assertEqual(report["status"], "fail")
        self.assertEqual(report["checks"]["blank_pages"]["details"]["pages"], [2, 4])
        self.assertEqual(report["checks"]["pdf_acceptance"]["status"], "fail")
        self.assertEqual(report["reviews"][0]["status"], "fail")
        self.assertEqual(report["pdf_sha256"], digest)
        self.assertEqual(hashlib.sha256((output / "book.pdf").read_bytes()).hexdigest(), digest)

    def test_folio_only_pages_block_pdf_acceptance_with_matching_hash(self):
        entry = self.project / "folios.typ"
        entry.write_text(
            "#set document(date: none)\n"
            "#set page(width: 145mm, height: 210mm, margin: 22mm)\n"
            "#page(footer: align(center)[7])[]\n"
            "#page(footer: [\n"
            "  #place(left, rect(width: 9mm, height: 4mm, fill: blue))\n"
            "  #align(center)[7]\n"
            "])[]\n"
            "#page()[#v(25mm)\n42]\n"
            "#page(header: align(center)[iv])[]\n",
            encoding="utf-8",
        )
        _, output, _ = self.build("folio-proof", source=entry)
        digest = hashlib.sha256((output / "book.pdf").read_bytes()).hexdigest()

        review = self.project / "review.md"
        review.write_text(f"# Приёмка PDF\n\nPDF-SHA-256 = {digest}\n", encoding="utf-8")
        self.manifest.update(
            entry=entry.name,
            chapters=[],
            files=[],
            expected_pages=4,
            reviews=[{
                "name": "Визуальная приёмка",
                "scope": "pdf",
                "status": "pass",
                "path": "review.md",
            }],
        )
        self.pin(entry)

        process, output, report = self.build("folio-approval")
        self.assertEqual(process.returncode, 1, report)
        self.assertEqual(report["status"], "fail")
        self.assertEqual(report["checks"]["blank_pages"]["details"]["pages"], [1, 4])
        self.assertEqual(report["checks"]["blank_pages"]["details"]["checked_pages"], 4)
        failures = {name for name, check in report["checks"].items() if check["status"] == "fail"}
        self.assertEqual(failures, {"blank_pages", "pdf_acceptance"}, report)
        self.assertEqual(report["reviews"][0]["declared_status"], "pass")
        self.assertEqual(report["reviews"][0]["status"], "fail")
        self.assertEqual(report["reviews"][0]["expected_sha256"], digest)
        self.assertEqual(report["reviews"][0]["actual_sha256"], digest)
        self.assertEqual(hashlib.sha256((output / "book.pdf").read_bytes()).hexdigest(), digest)

    def test_graphic_folio_pages_block_pdf_acceptance_with_matching_hash(self):
        glyphs = self.project / "glyphs.typ"
        vector = self.project / "folio-path.svg"
        raster = self.project / "folio-raster.png"
        for graphic, digits, options in [(vector, "12", []), (raster, "28", ["--ppi", "600"])]:
            glyphs.write_text(
                "#set page(width: 14pt, height: 11pt, margin: 0pt, fill: white)\n"
                "#set text(size: 11pt)\n"
                f"#align(center + horizon)[{digits}]\n",
                encoding="utf-8",
            )
            subprocess.run(
                ["typst", "compile", *options, str(glyphs), str(graphic)],
                check=True,
                capture_output=True,
                timeout=30,
            )
        self.assertIn("<path", vector.read_text(encoding="utf-8"))

        entry = self.project / "graphic-folios.typ"
        entry.write_text(
            "#set document(date: none)\n"
            "#set page(width: 145mm, height: 210mm, margin: 22mm)\n"
            '#let vector = image("folio-path.svg", width: 14pt)\n'
            '#let bitmap = image("folio-raster.png", width: 14pt)\n'
            "#page(footer: align(center, vector))[]\n"
            "#page(header: align(center, bitmap))[]\n"
            "#page()[#circle(radius: 22mm, fill: blue)]\n"
            "#page(footer: [\n"
            "  #place(center, dx: 16pt, circle(radius: 3pt, fill: blue))\n"
            "  #align(center, vector)\n"
            "])[]\n",
            encoding="utf-8",
        )
        _, output, _ = self.build("graphic-folio-proof", source=entry)
        pdf = output / "book.pdf"
        digest = hashlib.sha256(pdf.read_bytes()).hexdigest()
        text = subprocess.check_output(["pdftotext", str(pdf), "-"], timeout=30)
        self.assertEqual(text.strip(), b"")

        review = self.project / "review.md"
        review.write_text(f"# Приёмка PDF\n\nPDF-SHA-256 = {digest}\n", encoding="utf-8")
        self.manifest.update(
            entry=entry.name,
            chapters=[],
            files=[],
            expected_pages=4,
            font_prefixes=[],
            reviews=[{
                "name": "Визуальная приёмка",
                "scope": "pdf",
                "status": "pass",
                "path": "review.md",
            }],
        )
        for path in (entry, vector, raster):
            self.pin(path)

        process, output, report = self.build("graphic-folio-approval")
        self.assertEqual(process.returncode, 1, report)
        self.assertEqual(report["status"], "fail")
        images = report["checks"]["raster_inventory"]["details"]["images"]
        self.assertEqual([image["page"] for image in images], [2])
        self.assertEqual(report["checks"]["blank_pages"]["details"]["pages"], [1, 2])
        self.assertEqual(report["checks"]["blank_pages"]["details"]["checked_pages"], 4)
        failures = {name for name, check in report["checks"].items() if check["status"] == "fail"}
        self.assertEqual(failures, {"blank_pages", "pdf_acceptance"}, report)
        self.assertEqual(report["reviews"][0]["declared_status"], "pass")
        self.assertEqual(report["reviews"][0]["status"], "fail")
        self.assertEqual(report["reviews"][0]["expected_sha256"], digest)
        self.assertEqual(report["reviews"][0]["actual_sha256"], digest)
        self.assertEqual(hashlib.sha256((output / "book.pdf").read_bytes()).hexdigest(), digest)

    def test_print_spec_checks_trim_media_and_bleed_with_matching_hash(self):
        entry = self.project / "print-spec.typ"
        entry.write_text(
            "#set document(date: none)\n"
            "#set page(width: 145mm, height: 210mm, binding: left,\n"
            "  bleed: (top: 3mm, bottom: 4mm, inside: 0mm, outside: 5mm))\n"
            "First page for print.\n"
            "#pagebreak()\n"
            "Second page for print.\n",
            encoding="utf-8",
        )
        _, output, _ = self.build("press-proof", source=entry)
        digest = hashlib.sha256((output / "book.pdf").read_bytes()).hexdigest()

        review = self.project / "review.md"
        review.write_text(f"# Приёмка PDF\n\nPDF-SHA-256 = {digest}\n", encoding="utf-8")
        self.manifest.update(
            entry=entry.name,
            chapters=[],
            files=[],
            expected_pages=2,
            reviews=[{
                "name": "Визуальная приёмка",
                "scope": "pdf",
                "status": "pass",
                "path": "review.md",
            }],
        )
        self.pin(entry)

        trim = [145, 210]
        bleed = {"top": 3, "bottom": 4, "inside": 0, "outside": 5}
        required = {"source": "Тестовое ТЗ", "bleed_mm": bleed, "binding": "left"}
        explicit = {**required, "media_mm": [150, 217], "tolerance_mm": 0.1}
        cases = {
            "approved": (trim, explicit, None),
            "derived_media": (trim, required, None),
            "wrong_trim": ([146, 210], explicit, "trim"),
            "wrong_media": (trim, {**explicit, "media_mm": [149, 217]}, "print_geometry"),
            "swapped_bleed": (
                trim,
                {**explicit, "bleed_mm": {**bleed, "inside": 5, "outside": 0}},
                "print_geometry",
            ),
        }
        for case, (trim_mm, print_spec, failed_check) in cases.items():
            with self.subTest(case=case):
                self.manifest.update(trim_mm=trim_mm, print_spec=print_spec)
                self.write_manifest()
                process, output, report = self.build(case)
                accepted = failed_check is None
                self.assertEqual(process.returncode, 0 if accepted else 1, report)
                expected_failures = set() if accepted else {failed_check, "pdf_acceptance"}
                failures = {name for name, check in report["checks"].items() if check["status"] == "fail"}
                self.assertEqual(failures, expected_failures, report)
                statuses = {
                    "trim": "fail" if failed_check == "trim" else "pass",
                    "print_geometry": "fail" if failed_check == "print_geometry" else "pass",
                    "pdf_acceptance": "pass" if accepted else "fail",
                }
                for name, status in statuses.items():
                    self.assertEqual(report["checks"][name]["status"], status, report)
                geometry = report["checks"]["print_geometry"]["details"]
                self.assertEqual(geometry["source"], required["source"])
                self.assertEqual(geometry["tolerance_mm"], 0.1)
                self.assertEqual([page["page"] for page in geometry["pages"]], [1, 2])
                if accepted:
                    self.assertEqual(geometry["expected_media_mm"], [150, 217])
                    self.assertEqual(
                        [page["expected_bleed_mm"] for page in geometry["pages"]],
                        [
                            {"top": 3, "right": 5, "bottom": 4, "left": 0},
                            {"top": 3, "right": 0, "bottom": 4, "left": 5},
                        ],
                    )
                if case == "wrong_trim":
                    self.assertEqual(report["checks"]["trim"]["details"]["mismatches"], [1, 2])
                if case in {"wrong_media", "swapped_bleed"}:
                    self.assertEqual(geometry["mismatches"], [
                        {
                            "page": page,
                            "media": case == "wrong_media",
                            "bleed_sides": ["right", "left"] if case == "swapped_bleed" else [],
                        }
                        for page in (1, 2)
                    ])
                self.assertEqual(report["reviews"][0]["status"], statuses["pdf_acceptance"])
                self.assertEqual(report["reviews"][0]["expected_sha256"], digest)
                self.assertEqual(report["reviews"][0]["actual_sha256"], digest)
                self.assertEqual(hashlib.sha256((output / "book.pdf").read_bytes()).hexdigest(), digest)

    def test_print_spec_accepts_zero_bleed_on_physical_sides(self):
        sides = {"top": 0, "right": 0, "bottom": 0, "left": 0}
        self.manifest["print_spec"] = {"source": "Печать без вылетов", "bleed_mm": sides}
        self.write_manifest()
        process, _, report = self.build("zero-bleed")
        self.assertEqual(process.returncode, 0, report)
        geometry = report["checks"]["print_geometry"]
        self.assertEqual(geometry["status"], "pass")
        self.assertEqual(geometry["details"]["mismatches"], [])
        self.assertEqual(geometry["details"]["expected_media_mm"], [145, 210])
        self.assertEqual([page["bleed_mm"] for page in geometry["details"]["pages"]], [sides] * 4)

    def test_print_spec_rejects_incomplete_or_mixed_bleed_sides(self):
        cases = {
            "missing_side": {"top": 3, "bottom": 4, "inside": 0},
            "mixed_sides": {"top": 3, "bottom": 4, "inside": 0, "right": 5},
            "extra_side": {"top": 3, "bottom": 4, "inside": 0, "outside": 5, "left": 0},
        }
        for case, bleed in cases.items():
            with self.subTest(case=case):
                self.manifest["print_spec"] = {"source": "Тестовое ТЗ", "bleed_mm": bleed, "binding": "left"}
                self.write_manifest()
                process, output, report = self.build(case)
                self.assertEqual(process.returncode, 1, report)
                self.assertEqual(report["checks"]["manifest"]["status"], "fail")
                self.assertFalse((output / "book.pdf").exists())

    def test_starter_has_no_blank_pages_between_chapters(self):
        process, output, report = self.build("pagination")
        self.assertEqual(process.returncode, 0, report)
        self.assertEqual(report["checks"]["page_count"]["details"]["actual"], 4)
        self.assertEqual(report["checks"]["blank_pages"]["status"], "pass")
        self.assertEqual(report["checks"]["blank_pages"]["details"]["pages"], [])
        text = subprocess.check_output(
            ["pdftotext", "-layout", str(output / "book.pdf"), "-"],
            text=True,
            encoding="utf-8",
            timeout=30,
        )
        pages = text.removesuffix("\f").split("\f")
        self.assertEqual(len(pages), 4)
        self.assertTrue(all(page.strip() for page in pages))
        self.assertIn("Пустой причал", pages[2])
        self.assertIn("Вторая запись", pages[3])


if __name__ == "__main__":
    unittest.main()
