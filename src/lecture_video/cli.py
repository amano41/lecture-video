#!/usr/bin/env python3
"""Create narrated lesson MP4s from slides and narration."""
import argparse
from contextlib import ExitStack
import hashlib
import io
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import urllib.parse
import urllib.request
import wave
from pathlib import Path

import pymupdf

from .narration import match_script
from .slide_sources import open_powerpoint, open_slides

ROOT = Path(__file__).resolve().parent


def post_json(url, payload=None, params=None):
    if params:
        url += "?" + urllib.parse.urlencode(params)
    data = b"" if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=180) as resp:
        return resp.read()


def make_voice(text, cfg, cachedir):
    engine = cfg["engine_url"].rstrip("/")
    sid = int(cfg["speaker_id"])
    fields = ["engine_url", "speaker_id", "speed_scale", "pitch_scale", "intonation_scale",
              "volume_scale", "pause_length_scale", "pre_silence_s", "post_silence_s", "sample_rate"]
    digest = hashlib.sha256(json.dumps([text, {k: cfg[k] for k in fields}], ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
    wavfile = cachedir / f"{digest}.wav"
    if wavfile.exists():
        return wavfile
    try:
        query = json.loads(post_json(engine + "/audio_query", params={"text": text, "speaker": sid}))
        query.update({
            "outputSamplingRate": cfg["sample_rate"],
            "speedScale": float(cfg["speed_scale"]),
            "pitchScale": float(cfg["pitch_scale"]),
            "intonationScale": float(cfg["intonation_scale"]),
            "volumeScale": float(cfg["volume_scale"]),
            "pauseLengthScale": cfg["pause_length_scale"],
            "prePhonemeLength": float(cfg["pre_silence_s"]),
            "postPhonemeLength": float(cfg["post_silence_s"]),
        })
        audio = post_json(engine + "/synthesis", payload=query, params={"speaker": sid})
    except OSError as exc:
        raise RuntimeError(f"VOICEVOX ENGINEに接続できません: {engine} （エディタ/エンジンを起動してください）") from exc
    with wave.open(io.BytesIO(audio)) as wav:
        if wav.getframerate() != cfg["sample_rate"]:
            raise ValueError("VOICEVOXが返したWAVのサンプリングレートが設定と異なります")
    with tempfile.NamedTemporaryFile(dir=cachedir, delete=False) as tmp:
        temporary = Path(tmp.name)
    try:
        temporary.write_bytes(audio)
        temporary.replace(wavfile)
    finally:
        temporary.unlink(missing_ok=True)
    return wavfile


def write_silence(target, milliseconds):
    frames = round(target.getframerate() * milliseconds / 1000)
    width = target.getsampwidth()
    sample = b"\x80" if width == 1 else bytes(width)
    target.writeframes(sample * (frames * target.getnchannels()))


def join_wavs(wavfiles, outpath, sentence_pause_ms, end_pause_ms, *, start_pause_ms=0):
    params = None
    with wave.open(str(outpath), "wb") as target:
        for index, wavfile in enumerate(wavfiles):
            with wave.open(str(wavfile), "rb") as source:
                current = (source.getnchannels(), source.getsampwidth(), source.getframerate(), source.getcomptype())
                if params is None:
                    params = current
                    target.setnchannels(current[0])
                    target.setsampwidth(current[1])
                    target.setframerate(current[2])
                    write_silence(target, start_pause_ms)
                elif current != params:
                    raise ValueError("VOICEVOXのWAV音声形式が揃っていません")
                target.writeframes(source.readframes(source.getnframes()))
            pause_ms = end_pause_ms if index == len(wavfiles) - 1 else sentence_pause_ms
            write_silence(target, pause_ms)


def encode_slide(image, audio, outfile, *, width, height, fps, padding_color):
    with wave.open(str(audio), "rb") as wav:
        duration = wav.getnframes() / wav.getframerate()
    duration = math.ceil(duration * fps) / fps
    pixmap = pymupdf.Pixmap(str(image))
    # One dimension fills the canvas; round the other to an even pixel count
    # for yuv420p. Never crop the page or add padding on both axes.
    if pixmap.width * height >= pixmap.height * width:
        scaled_width = width
        scaled_height = max(2, min(height, 2 * round(pixmap.height * width / pixmap.width / 2)))
    else:
        scaled_height = height
        scaled_width = max(2, min(width, 2 * round(pixmap.width * height / pixmap.height / 2)))
    filter_str = f"scale={scaled_width}:{scaled_height},setsar=1,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:0x{padding_color[1:]},format=yuv420p"
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-loop", "1", "-framerate", str(fps), "-i", str(image), "-i", str(audio), "-vf", filter_str, "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-r", str(fps), "-af", "apad", "-c:a", "pcm_s16le", "-t", f"{duration:.9f}", "-movflags", "+faststart", str(outfile)]
    subprocess.run(cmd, check=True)
    return duration


def concat_movies(clip_paths, dest, outdir):
    listfile = outdir / f"concat-{dest.stem}.txt"
    entries = []
    for p, duration in clip_paths:
        path = p.resolve().as_posix().replace("'", "'\\''")
        entries.append(f"file '{path}'")
        entries.append(f"duration {duration:.9f}")
    listfile.write_text("\n".join(entries) + "\n", encoding="utf-8")
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listfile), "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(dest)], check=True)


POWERPOINT = {".ppt", ".pptx"}
AUDIO_RATES = {7350, 8000, 11025, 12000, 16000, 22050, 24000, 32000, 44100, 48000, 64000, 88200, 96000}


def read_settings(path):
    settings = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(settings, dict):
        raise ValueError(f"{path}: JSONオブジェクトを指定してください")
    return settings


def load_settings(path):
    config = read_settings(ROOT / "settings.json")
    custom = read_settings(path) if path else {}
    slides = custom.pop("slides", {})
    for group, values in custom.items():
        if group not in config or not isinstance(values, dict):
            raise ValueError(f"不正な設定カテゴリ: {group}")
        unknown = values.keys() - config[group].keys()
        if unknown:
            raise ValueError(f"{group}: 未定義の設定 {', '.join(unknown)}")
        config[group].update(values)
        if group in ("voice", "audio"):
            for slide in config["slides"].values():
                for field in values:
                    slide.pop(field, None)
    if not isinstance(slides, dict):
        raise ValueError("slides: JSONオブジェクトを指定してください")
    for key, overrides in slides.items():
        if not isinstance(overrides, dict):
            raise ValueError(f"slides.{key}: JSONオブジェクトを指定してください")
        config["slides"].setdefault(key, {}).update(overrides)
    return config


def canvas(page, video):
    width, height = video["width"], video["height"]
    for value in (width, height):
        if value is not None and (type(value) is not int or value <= 0 or value % 2):
            raise ValueError("width・heightは正の偶数で指定してください")
    if width is None and height is None:
        return max(2, 2 * round(page.width)), max(2, 2 * round(page.height))
    if width is None:
        width = max(2, 2 * round(height * page.width / page.height / 2))
    if height is None:
        height = max(2, 2 * round(width * page.height / page.width / 2))
    return width, height


def render_settings(args, scripts, first_page):
    config = load_settings(args.config)
    video = config["video"].copy()
    voice = config["voice"] | config["audio"]
    for name in video:
        if getattr(args, name) is not None:
            video[name] = getattr(args, name)
    video["width"], video["height"] = canvas(first_page, video)
    if not isinstance(video["fps"], (float, int)) or not math.isfinite(video["fps"]) or video["fps"] <= 0:
        raise ValueError("fpsは有限の正数で指定してください")
    if not re.fullmatch(r"#[0-9A-Fa-f]{6}", str(video["padding_color"])):
        raise ValueError("padding_colorは #RRGGBB で指定してください")
    overrides = {k: getattr(args, k) for k in voice if getattr(args, k) is not None}
    speech_settings = []
    for script in scripts:
        local = config["slides"].get(str(script.number), {})
        if not isinstance(local, dict) or local.keys() - (voice.keys() - {"sample_rate"}):
            raise ValueError(f"slides.{script.number}: スライド別の音声設定が不正です")
        local = voice | local | overrides
        for name in ("slide_start_pause_ms", "sentence_pause_ms", "slide_end_pause_ms"):
            pause = local[name]
            if type(pause) not in (int, float) or not math.isfinite(pause) or pause < 0:
                raise ValueError(f"{name}は0以上の有限のミリ秒数で指定してください")
        if type(local["sample_rate"]) is not int or local["sample_rate"] not in AUDIO_RATES:
            raise ValueError("sample_rateにはAAC対応のサンプリングレートを指定してください")
        scale = local["pause_length_scale"]
        if type(scale) not in (int, float) or not math.isfinite(scale) or scale < 0:
            raise ValueError("pause_length_scaleは0以上の有限の数値で指定してください")
        speech_settings.append(local)
    return video, speech_settings


def output_path(source, out):
    if out is None:
        return Path("build") / source.with_suffix(".mp4").name
    path = Path(out)
    if path.is_dir() or str(out).endswith((os.sep, os.altsep or os.sep)):
        return path / source.with_suffix(".mp4").name
    return path


def voice_cache():
    # Windows uses a per-user temp directory. Unix may share /tmp across users.
    name = f"lecture-video-{os.getuid()}" if os.name == "posix" else "lecture-video"
    cache = Path(tempfile.gettempdir()) / name
    cache.mkdir(mode=0o700, exist_ok=True)
    if os.name == "posix" and (cache.is_symlink() or cache.stat().st_uid != os.getuid()):
        raise ValueError(f"音声キャッシュの所有者を確認してください: {cache}")
    return cache


def run(args):
    source = args.source or args.powerpoint
    if not source or (args.powerpoint and args.source):
        raise ValueError("映像ソースを1つ指定してください")
    ext = source.suffix.lower()
    if ext not in POWERPOINT | {".pdf"} or (args.powerpoint and ext not in POWERPOINT):
        raise ValueError("位置引数はPowerPoint、--sourceはPowerPointまたはPDFです")
    if ext == ".pdf" and not args.script:
        raise ValueError("PDFには --script が必要です")
    script_path = args.script or source
    for path in (source, script_path):
        if not path.is_file():
            raise ValueError(f"入力ファイルがありません: {path}")
    script_ext = script_path.suffix.lower()
    if script_ext not in POWERPOINT | {".md", ".markdown"}:
        raise ValueError(f"原稿はMarkdownまたはPowerPointで指定してください: {script_path}")

    with ExitStack() as stack:
        app = None
        if ext in POWERPOINT or script_ext in POWERPOINT:
            app = stack.enter_context(open_powerpoint())
        visual = stack.enter_context(open_slides(source, app))
        if not visual.pages:
            raise ValueError(f"ページがありません: {source}")
        notes = None
        if script_ext in POWERPOINT:
            notes = visual if source.samefile(script_path) else stack.enter_context(open_slides(script_path, app))
        scripts = match_script(script_path, visual.pages, notes)
        for i, (page, script) in enumerate(zip(visual.pages, scripts), 1):
            chars = sum(map(len, script.lines))
            print(f"{i}. {page.title or '（無題）'} ← {script_path.name} / {script.label} ({chars}文字)")
            if not 300 <= chars <= 600:
                print(f"  注意: {script.label} {chars}文字（目標300〜600文字）")
        if args.check:
            return

        dest = output_path(source, args.out).absolute()
        if dest.exists():
            if not dest.is_file() or any(dest.samefile(p) for p in (source, script_path, args.config, ROOT / "settings.json") if p):
                raise ValueError(f"出力ファイルに指定できません: {dest}")
        video, speech_settings = render_settings(args, scripts, visual.pages[0])
        dest.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="lecture-video-") as temporary:
            work = Path(temporary)
            images = []
            for i in range(len(scripts)):
                image = work / f"slide-{i + 1:03}.png"
                visual.export(i, image)
                images.append(image)
            stack.close()

            cache = voice_cache()
            clips = []
            for image, script, local in zip(images, scripts, speech_settings):
                audio = image.with_suffix(".wav")
                print(f"{script.label}: 音声合成")
                parts = [make_voice(s, local, cache) for s in script.lines]
                join_wavs(parts, audio, local["sentence_pause_ms"], local["slide_end_pause_ms"],
                          start_pause_ms=local["slide_start_pause_ms"])
                clip = image.with_suffix(".mov")
                clips.append((clip, encode_slide(image, audio, clip, **video)))
            movie = work / "final.mp4"
            concat_movies(clips, movie, work)
            shutil.move(movie, dest)
    print(f"完成: {dest}")


def main():
    ap = argparse.ArgumentParser(description="スライドと読み上げ原稿から講義動画を制作")
    ap.add_argument("powerpoint", type=Path, nargs="?")
    ap.add_argument("--source", "--pdf", type=Path)
    ap.add_argument("--script", type=Path)
    ap.add_argument("--out", metavar="PATH", help="出力ファイル名またはディレクトリ（既定: build/<映像ソース名>.mp4）")
    ap.add_argument("--config", type=Path)
    ap.add_argument("--check", action="store_true")
    for name in ("speaker-id", "sample-rate", "width", "height"):
        ap.add_argument("--" + name, type=int)
    ap.add_argument("--pause-length-scale", type=float, help="文中の句読点などの間の長さ（倍率、既定1.0）")
    ap.add_argument("--slide-start-pause-ms", type=float, help="各スライドの冒頭に追加する無音（ミリ秒）")
    for name in ("speed-scale", "pitch-scale", "intonation-scale", "volume-scale", "fps",
                 "pre-silence-s", "post-silence-s", "sentence-pause-ms", "slide-end-pause-ms"):
        ap.add_argument("--" + name, type=float)
    ap.add_argument("--engine-url")
    ap.add_argument("--padding-color")
    try:
        run(ap.parse_args())
    except (ValueError, OSError, RuntimeError) as exc:
        ap.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
