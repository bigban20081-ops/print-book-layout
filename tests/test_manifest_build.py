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
TOOLS = ("typst", "pdfinfo", "pdffonts", "pdfimages", "pdftoppm")
VECTOR = '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><rect width="10" height="10" fill="blue"/></svg>'


@unittest.skipUnless(all(shutil.which(tool) for tool in TOOLS), "requires Typst 0.15+ and Poppler")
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
        self.config.write_text(json.dumps(self.manifest, ensure_ascii=False), encoding="utf-8")

    def build(self, output_name):
        output = self.project / output_name
        process = subprocess.run(
            [sys.executable, str(RUNNER), "--manifest", str(self.config), "--output-dir", str(output)],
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


if __name__ == "__main__":
    unittest.main()
