import hashlib
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "print-book-layout/scripts"))
from cover_link import CoverLinkError, check_cover_link


class CoverLinkTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.report = Path(scratch.name).resolve() / "report.json"
        self.pdf = self.report.with_name("book.pdf")
        self.pdf.write_bytes(b"120-page approved test block")
        self.pages = 120
        self.spec = SimpleNamespace(
            pdf_sha256=self.read_pdf(self.pdf)["sha256"], page_count=self.pages,
            paper="Офсет 90 г/м²", template="Согласованная развёртка, редакция 2",
            back_mm=145, spine_mm=7, front_mm=145, height_mm=210,
        )
        self.trim_mm = (297, 210)
        self.block_report = {
            "status": "pass", "paper": self.spec.paper, "pdf_sha256": self.spec.pdf_sha256,
            "cover_for": None, "checks": {"page_count": {"details": {"actual": self.pages}}},
        }

    def read_pdf(self, path):
        self.assertEqual(path, self.pdf)
        return {"sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "pages": self.pages}

    def result(self):
        self.report.write_text(json.dumps(self.block_report), encoding="utf-8")
        return check_cover_link(self.spec, self.trim_mm, 0.1, self.report, self.read_pdf)

    def test_exact_interior_and_template_pass(self):
        status, summary, details = self.result()
        self.assertEqual(status, "pass", summary)
        self.assertEqual(details["template_trim_mm"], [297, 210])
        self.assertEqual(details["actual"]["sha256"], self.spec.pdf_sha256)
        self.assertEqual(details["mismatches"], [])

    def test_old_report_cannot_approve_replaced_pdf(self):
        self.pdf.write_bytes(b"revised block with a different paragraph")
        status, summary, details = self.result()
        self.assertEqual(status, "fail", summary)
        self.assertEqual(details["mismatches"], ["pdf_sha256"])
        self.assertIn(self.spec.pdf_sha256, summary)
        self.assertIn(details["actual"]["sha256"], summary)

    def test_rebuilt_block_on_different_paper_requires_cover_review(self):
        self.block_report["paper"] = "Мелованная 130 г/м²"
        status, summary, details = self.result()
        self.assertEqual(status, "fail", summary)
        self.assertEqual(details["mismatches"], ["paper"])
        self.assertIn(self.spec.paper, summary)
        self.assertIn(self.block_report["paper"], summary)

    def test_page_count_and_spine_width_are_checked_separately(self):
        self.pages = 124
        self.block_report["checks"]["page_count"]["details"]["actual"] = self.pages
        self.spec.spine_mm = 8
        status, summary, details = self.result()
        self.assertEqual(status, "fail", summary)
        self.assertEqual(details["mismatches"], ["page_count", "cover_trim"])
        self.assertEqual(details["template_trim_mm"], [298, 210])
        self.assertIn("120", summary)
        self.assertIn("124", summary)

    def test_failing_or_mismatched_block_report_is_rejected(self):
        self.block_report["status"] = "fail"
        self.block_report["checks"]["page_count"]["details"]["actual"] = 122
        status, summary, details = self.result()
        self.assertEqual(status, "fail", summary)
        self.assertEqual(details["mismatches"], ["interior_status", "page_count"])

    def test_cover_report_cannot_stand_in_for_interior_report(self):
        self.block_report["cover_for"] = {"template": "Тестовая обложка"}
        with self.assertRaisesRegex(CoverLinkError, "нужен отчёт сборки книжного блока"):
            self.result()

    def test_requires_paper_from_interior_manifest(self):
        del self.block_report["paper"]
        with self.assertRaisesRegex(CoverLinkError, "Задай paper в манифесте блока"):
            self.result()
