import io
import json
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import Mock, patch

from lecture_video.cli import canvas, join_wavs, load_settings, make_voice
from lecture_video.narration import match_script
from lecture_video.slide_sources import Page


class SlideTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "script.md"
        self.pages = [Page("Ａ B", 400, 300), Page("例", 400, 300)]

    def parse(self, text):
        self.path.write_text(text, encoding="utf-8")
        return match_script(self.path, self.pages)

    def test_numbered_script_after_separator(self):
        scripts = self.parse("# タイトル\n## スライド16\n- 一文。\n---\n## Slide 17\n続き。")
        self.assertEqual([(s.number, s.lines) for s in scripts], [(16, ["一文。"]), (17, ["続き。"])])

    def test_title_order_and_normalization(self):
        scripts = self.parse("## 例\n後半\n## AB\n前半")
        self.assertEqual([s.lines for s in scripts], [["前半"], ["後半"]])

    def test_separator_only(self):
        scripts = self.parse("一\n---\n二\n三")
        self.assertEqual([s.lines for s in scripts], [["一"], ["二", "三"]])

    def test_invalid_scripts(self):
        for text, error in [
            ("## 16\n一\n## 18\n二", "連番"),
            ("## 16\n---\n## 17\n二", "行1"),
            ("一", "原稿は1枚"),
            ("## AB\n一\n## ＡＢ\n二", "重複"),
            ("## AB\n一\n## C\n二", "映像2ページ"),
        ]:
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, error):
                self.parse(text)

    def test_empty_external_notes(self):
        notes = Mock(pages=self.pages)
        notes.notes.side_effect = ["one", "\r\n"]
        with self.assertRaisesRegex(ValueError, "スライド2"):
            match_script(Path("notes.ppt"), self.pages, notes)

    def test_sizes(self):
        for width, height, expected in [(None, None, (800, 600)), (320, None, (320, 240)),
                                        (None, 180, (240, 180)), (320, 320, (320, 320))]:
            with self.subTest(expected=expected):
                self.assertEqual(canvas(self.pages[0], dict(width=width, height=height)), expected)

    def test_partial_config_precedence(self):
        defaults = load_settings(None)
        defaults["slides"] = {"16": {"speed_scale": 2, "volume_scale": 2}}
        (self.root / "settings.json").write_text(json.dumps(defaults), encoding="utf8")
        self.path.write_text('{"slides":{"16":{"pitch_scale":0.1}},"voice":{"speed_scale":1.5}}', encoding="utf8")
        with patch("lecture_video.cli.ROOT", self.root):
            merged = load_settings(self.path)
        self.assertEqual(merged["voice"]["speed_scale"], 1.5)
        self.assertEqual(merged["slides"]["16"], {"volume_scale": 2, "pitch_scale": 0.1})
        self.assertEqual(merged["video"], defaults["video"])

    def test_pause_scale_in_synthesis_and_cache(self):
        settings = load_settings(None)
        cfg = settings["voice"] | settings["audio"]
        audio = io.BytesIO()
        with wave.open(audio, "wb") as wav:
            wav.setparams((1, 2, cfg["sample_rate"], 0, "NONE", ""))
            wav.writeframes(b"\0\0")
        responses = [b'{"pauseLength":null}', audio.getvalue()] * 2
        with patch("lecture_video.cli.post_json", side_effect=responses) as post:
            default = make_voice("一、二。", cfg, self.root)
            adjusted = make_voice("一、二。", cfg | {"pause_length_scale": 1.5}, self.root)
            cached = make_voice("一、二。", cfg | {"sentence_pause_ms": 320}, self.root)
        self.assertEqual(default, cached)
        self.assertNotEqual(default, adjusted)
        queries = [call.kwargs["payload"] for call in post.call_args_list if "payload" in call.kwargs]
        self.assertEqual([q["pauseLengthScale"] for q in queries], [1.0, 1.5])

    def test_slide_pauses_surround_recorded_audio(self):
        part = self.root / "part.wav"
        with wave.open(str(part), "wb") as wav:
            wav.setparams((1, 2, 1000, 0, "NONE", ""))
            wav.writeframes(b"\x01\x00")
        output = self.root / "slide.wav"
        for start in (0, 600, 900):
            with self.subTest(start=start):
                join_wavs([part, part], output, 300, 900, start_pause_ms=start)
                with wave.open(str(output), "rb") as wav:
                    data = wav.readframes(wav.getnframes())
                silence = b"\x00\x00"
                tone = b"\x01\x00"
                self.assertEqual(data, silence * start + tone + silence * 300 + tone + silence * 900)
