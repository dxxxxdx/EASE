from types import SimpleNamespace
from unittest import TestCase

import numpy as np

from ease.vision.recognizer import _ocr_lines


class OCRApiTest(TestCase):
    def test_numpy_results_include_all_fields(self):
        boxes = np.arange(16).reshape(2, 4, 2)
        result = SimpleNamespace(boxes=boxes, txts=("绝密蛋", "永恒蛋"),
                                 scores=np.array([0.95, 0.99]))
        rows = list(_ocr_lines(result))
        np.testing.assert_array_equal(rows[1][0], boxes[1])
        self.assertEqual(rows[1][1:], ("永恒蛋", 0.99))

    def test_empty_results(self):
        for boxes in (None, np.empty((0, 4, 2))):
            self.assertEqual(list(_ocr_lines(SimpleNamespace(boxes=boxes))), [])
        self.assertEqual(list(_ocr_lines((None, None))), [])

    def test_incomplete_results_are_not_silently_truncated(self):
        bad = SimpleNamespace(boxes=np.zeros((2, 4, 2)), txts=("永恒蛋",), scores=(0.98,))
        with self.assertRaises(ValueError):
            list(_ocr_lines(bad))
