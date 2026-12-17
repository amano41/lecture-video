import tempfile
import unittest
from pathlib import Path

from lecture_video.cli import output_path


class OutputPathTests(unittest.TestCase):
    source = Path("原稿") / "講義.v2.pptx"

    def test_default(self):
        self.assertEqual(output_path(self.source, None), Path("build/講義.v2.mp4"))

    def test_explicit_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # An existing directory can itself have an extension.
            directory = root / "資料.2026"
            directory.mkdir()
            for argument, expected in [
                (str(directory), directory / "講義.v2.mp4"),
                (str(root / "新規") + "/", root / "新規/講義.v2.mp4"),
                (str(root / "配布/動画.mp4"), root / "配布/動画.mp4"),
                (str(root / "動画"), root / "動画"),
            ]:
                with self.subTest(argument=argument):
                    self.assertEqual(output_path(self.source, argument), expected)
