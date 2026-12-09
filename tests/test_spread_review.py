from pathlib import Path
import struct
import sys
import tempfile
import unittest
import zlib


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "print-book-layout" / "scripts"))
from spread_review import SpreadReviewError, write_spread_review


def _chunk(name, data):
    return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))


def _pixel_png(red):
    return b"".join([
        b"\x89PNG\r\n\x1a\n",
        _chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)),
        _chunk(b"IDAT", zlib.compress(bytes((0, red, 0, 0)))),
        _chunk(b"IEND", b""),
    ])


class SpreadReviewTests(unittest.TestCase):
    def setUp(self):
        output = tempfile.TemporaryDirectory()
        self.addCleanup(output.cleanup)
        self.output = Path(output.name)

    def render(self, values, *, previous=False, pad=1):
        folder = self.output / ("previous/pages" if previous else "pages")
        folder.mkdir(parents=True)
        for page, value in enumerate(values, 1):
            (folder / f"page-{page:0{pad}d}.png").write_bytes(_pixel_png(value))

    def review(self, pages, previous_pages=None, binding="left"):
        data = write_spread_review(self.output, pages, previous_pages, binding)
        self.assertEqual(data["file"], "spreads.html")
        html = (self.output / data["file"]).read_text(encoding="utf-8")
        return data, html

    def test_current_pages_are_shown_in_physical_spreads(self):
        self.render([1, 2, 3, 4, 5], pad=2)
        data, html = self.review(5)
        self.assertEqual(data["spreads"], 3)
        self.assertIsNone(data["changed_pages"])
        self.assertIsNone(data["changed_spreads"])
        self.assertIn('aria-hidden="true"></div><figure><a href="pages/page-01.png"', html)
        self.assertIn("Страницы 2–3", html)
        self.assertIn("Страницы 4–5", html)
        self.assertEqual(html.count('<img loading="lazy"'), 5)
        self.assertNotIn("Сравнение с предыдущей версией", html)

    def test_right_binding_places_first_page_left_and_reverses_the_pair(self):
        self.render([1, 2, 3])
        data, html = self.review(3, binding="right")
        self.assertEqual(data["binding"], "right")
        self.assertIn('<figcaption>1</figcaption></figure><div aria-hidden="true">', html)
        self.assertLess(html.index('href="pages/page-3.png"'), html.index('href="pages/page-2.png"'))

    def test_changed_and_added_pages_show_both_versions_with_original_links(self):
        self.render([1, 9, 3, 4, 5])
        self.render([1, 2, 3, 4], previous=True, pad=2)
        data, html = self.review(5, previous_pages=4)
        self.assertEqual(data["changed_pages"], [2, 5])
        self.assertEqual(data["changed_spreads"], [[2, 3], [4, 5]])
        differences = html.split('<section aria-labelledby="current">')[0]
        self.assertIn('href="previous/pages/page-02.png"', differences)
        self.assertIn('href="pages/page-2.png"', differences)
        self.assertIn('href="pages/page-5.png"', differences)
        self.assertIn("Страницы 5 нет", differences)
        self.assertNotIn('href="pages/page-1.png"', differences)

    def test_removed_pages_are_in_the_comparison(self):
        self.render([1, 2])
        self.render([1, 2, 3, 4], previous=True)
        data, html = self.review(2, previous_pages=4)
        self.assertEqual(data["spreads"], 2)
        self.assertEqual(data["changed_pages"], [3, 4])
        self.assertEqual(data["changed_spreads"], [[2, 3], [4]])
        self.assertIn('href="previous/pages/page-4.png"', html)
        self.assertIn("Страницы 4 нет", html)

    def test_identical_render_sets_have_no_changed_spreads(self):
        self.render([1, 2])
        self.render([1, 2], previous=True)
        data, html = self.review(2, previous_pages=2)
        self.assertEqual(data["changed_pages"], [])
        self.assertEqual(data["changed_spreads"], [])
        self.assertIn("Рендеры страниц совпадают.", html)

    def test_duplicate_physical_page_fails_before_writing_review(self):
        self.render([1, 2], pad=2)
        (self.output / "pages/page-1.png").write_bytes(_pixel_png(1))
        with self.assertRaises(SpreadReviewError):
            write_spread_review(self.output, pages=2)
        self.assertFalse((self.output / "spreads.html").exists())


if __name__ == "__main__":
    unittest.main()
