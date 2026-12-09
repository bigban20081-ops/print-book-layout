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
TOOLS = ("typst", "pdfinfo", "pdffonts", "pdfimages", "pdftoppm", "pdftotext", "pdftohtml", "tesseract")


@unittest.skipUnless(all(shutil.which(tool) for tool in TOOLS), "requires Typst 0.15+, Poppler and Tesseract")
class CoverProductionWorkflowTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.source = self.root / "source"
        shutil.copytree(SKILL / "assets/typst-starter", self.source)

    def read_manifest(self, name):
        return json.loads((self.source / name).read_text(encoding="utf-8"))

    def write_manifest(self, name, manifest):
        (self.source / name).write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")

    def edit_source(self, manifest, relative, replacements):
        path = self.source / relative
        content = path.read_text(encoding="utf-8")
        for before, after in replacements:
            self.assertIn(before, content)
            content = content.replace(before, after, 1)
        path.write_text(content, encoding="utf-8")
        [file] = [file for file in manifest["files"] if file["path"] == relative]
        file["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()

    def build(self, manifest, name, interior_report=None):
        output = self.root / name
        command = [sys.executable, str(RUNNER), "--manifest", str(self.source / manifest), "--output-dir", str(output)]
        if interior_report is not None:
            command.extend(("--interior-report", str(interior_report)))
        process = subprocess.run(command, capture_output=True, encoding="utf-8", timeout=30)
        report_path = output / "report.json"
        self.assertTrue(report_path.is_file(), process.stdout + process.stderr)
        report = json.loads(report_path.read_text(encoding="utf-8"))
        return process.returncode, output, report

    def test_same_cover_is_rejected_when_the_blocks_paper_changes(self):
        paper = "Офсет 90 г/м²"
        block = self.read_manifest("book.json")
        block["paper"] = paper
        self.edit_source(block, "book.typ", [
            ("#set document(title: book-title)", "#set document(title: book-title, date: none)"),
        ])
        self.write_manifest("book.json", block)
        code, interior, interior_report = self.build("book.json", "block")
        self.assertEqual(code, 0, interior_report)
        block_hash = interior_report["pdf_sha256"]

        cover = self.read_manifest("cover.json")
        self.edit_source(cover, "cover.typ", [
            ("#let spread = false", "#let spread = true"),
            ("#let spine-width = 0mm", "#let spine-width = 4mm"),
            ("#set document(title: cover-title)", "#set document(title: cover-title, date: none)"),
        ])
        cover.update(
            trim_mm=[294, 210],
            print_spec={"source": "Тестовая развёртка", "bleed_mm": dict.fromkeys(("left", "right", "top", "bottom"), 0)},
            cover_for={"pdf_sha256": block_hash, "page_count": 4, "paper": paper, "template": "Тестовая развёртка",
                       "back_mm": 145, "spine_mm": 4, "front_mm": 145, "height_mm": 210},
        )
        self.write_manifest("cover.json", cover)
        code, _, proof = self.build("cover.json", "cover-proof", interior / "report.json")
        self.assertEqual(code, 0, proof)
        self.assertEqual(proof["checks"]["cover_link"]["status"], "pass")
        self.assertEqual(proof["checks"]["cover_link"]["details"]["actual"]["sha256"], block_hash)
        self.assertEqual(proof["checks"]["cover_link"]["details"]["template_trim_mm"], [294, 210])

        cover_hash = proof["pdf_sha256"]
        receipt = self.source / "cover-acceptance.md"
        receipt.write_text(f"PDF-SHA-256 = {cover_hash}\n", encoding="utf-8")
        cover["reviews"] = [{"scope": "pdf", "name": "Приёмка обложки", "status": "pass", "path": receipt.name}]
        self.write_manifest("cover.json", cover)
        code, _, passed = self.build("cover.json", "cover-passed", interior / "report.json")
        self.assertEqual(code, 0, passed)
        self.assertEqual(passed["checks"]["pdf_acceptance"]["status"], "pass")

        block["paper"] = "Мелованная 130 г/м²"
        self.write_manifest("book.json", block)
        code, changed, changed_report = self.build("book.json", "block-on-other-paper")
        self.assertEqual(code, 0, changed_report)
        self.assertEqual(changed_report["pdf_sha256"], block_hash)
        code, output, failed = self.build("cover.json", "cover-failed", changed / "report.json")
        self.assertEqual(code, 1, failed)
        self.assertEqual(failed["pdf_sha256"], cover_hash)
        self.assertEqual(failed["reviews"][0]["actual_sha256"], failed["reviews"][0]["expected_sha256"])
        self.assertEqual(failed["checks"]["cover_link"]["details"]["mismatches"], ["paper"])
        self.assertEqual(failed["checks"]["cover_link"]["status"], "fail")
        self.assertEqual(failed["checks"]["pdf_acceptance"]["status"], "fail")
        self.assertTrue((output / "book.pdf").is_file())
