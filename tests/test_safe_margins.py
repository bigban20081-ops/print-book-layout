import sys
from pathlib import Path
import unittest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "print-book-layout" / "scripts"))
from book_manifest import PrintSpec
from print_geometry import PageBoxes
from safe_margins import SafeMarginsError, check_safe_margins


def bbox(pages):
    body = "".join(
        f'<page width="200" height="300">{words}</page>' for words in pages
    )
    return f'<html xmlns="http://www.w3.org/1999/xhtml"><body><doc>{body}</doc></body></html>'


def word(text, left, top, right, bottom):
    return f'<word xMin="{left}" yMin="{top}" xMax="{right}" yMax="{bottom}">{text}</word>'


class SafeMarginsTests(unittest.TestCase):
    def setUp(self):
        self.media = (10, 15, 210, 315)
        self.trim = (25, 30, 180, 295)
        self.spec = PrintSpec("Проба", (70.56, 105.83), 0.1,
                              {"top": 0, "right": 0, "bottom": 0, "left": 0}, "left",
                              {"top": 5, "bottom": 5, "inside": 5, "outside": 2})

    def test_insets_from_trim_with_mirrored_binding_and_rotation(self):
        geometry = [PageBoxes(index, rotation, self.media, self.media, self.trim, self.media)
                    for index, rotation in ((1, 0), (2, 0), (3, 90))]
        pages = [word("Подпись", 22, 36, 64, 47)] * 2 + [word("Поворот", 252, 22, 264, 65)]
        status, _, details = check_safe_margins(bbox(pages), geometry, self.spec)
        self.assertEqual(status, "fail")
        self.assertEqual(details["checked_words"], 3)
        failures = [(item["page"], item["side"], item["text"]) for item in details["violations"]]
        self.assertEqual(failures, [(1, "left", "Подпись"), (3, "top", "Поворот")])
        self.assertAlmostEqual(details["violations"][0]["actual_mm"], 2.469, places=3)

    def test_preserves_illustration_only_pages_with_other_text(self):
        geometry = [PageBoxes(index, 0, self.media, self.media, self.trim, self.media) for index in (1, 2)]
        status, _, details = check_safe_margins(bbox([word("Текст", 36, 36, 64, 47), ""]), geometry, self.spec)
        self.assertEqual(status, "pass")
        self.assertEqual(details["pages_without_text"], [2])
        self.assertEqual(details["violations"], [])
        no_text, _, _ = check_safe_margins(bbox(["", ""]), geometry, self.spec)
        self.assertEqual(no_text, "fail")

    def test_invalid_page_coordinates_fail_instead_of_skipping(self):
        geometry = [PageBoxes(1, 0, self.media, self.media, self.trim, self.media)]
        with self.assertRaises(SafeMarginsError):
            check_safe_margins(bbox([word("Текст", "nan", 36, 64, 47)]), geometry, self.spec)
        with self.assertRaises(SafeMarginsError):
            check_safe_margins(bbox([]), geometry, self.spec)


if __name__ == "__main__":
    unittest.main()
