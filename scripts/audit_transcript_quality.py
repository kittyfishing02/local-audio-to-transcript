#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any


def timestamp(seconds: float) -> str:
    whole = int(max(0.0, seconds))
    hours, rem = divmod(whole, 3600)
    minutes, secs = divmod(rem, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def ffprobe_duration(ffmpeg: str, source: Path) -> float:
    ffprobe = str(Path(ffmpeg).with_name("ffprobe")) if Path(ffmpeg).exists() else "ffprobe"
    if not Path(ffprobe).exists():
        ffprobe = shutil.which("ffprobe") or "ffprobe"
    result = subprocess.run(
        [
            ffprobe,
            "-hide_banner",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(source),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        return float(result.stdout.strip())
    except ValueError:
        return 0.0


def ffmpeg_decoded_duration(ffmpeg: str, source: Path) -> float:
    result = subprocess.run(
        [
            ffmpeg,
            "-hide_banner",
            "-nostats",
            "-i",
            str(source),
            "-map",
            "0:a",
            "-f",
            "null",
            "-",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    matches = re.findall(r"time=(\d+):(\d+):(\d+(?:\.\d+)?)", result.stderr)
    if not matches:
        return 0.0
    hours, minutes, seconds = matches[-1]
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def load_segments(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    segments = data.get("segments")
    if not isinstance(segments, list):
        raise ValueError(f"No segments list found in {path}")
    return [segment for segment in segments if isinstance(segment, dict)]


def count_low_confidence_words(segments: list[dict[str, Any]], threshold: float) -> tuple[int, int]:
    total = 0
    low = 0
    for segment in segments:
        words = segment.get("words") or []
        if not isinstance(words, list):
            continue
        for word in words:
            if not isinstance(word, dict):
                continue
            probability = word.get("probability")
            if not isinstance(probability, int | float):
                continue
            total += 1
            if probability < threshold:
                low += 1
    return low, total


def main() -> int:
    parser = argparse.ArgumentParser(description="Write a lightweight ASR quality and coverage audit.")
    parser.add_argument("--source-audio", required=True)
    parser.add_argument("--segments-json", required=True)
    parser.add_argument("--transcript", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument("--word-confidence-threshold", type=float, default=0.25)
    parser.add_argument("--coverage-gap-warning-seconds", type=float, default=60.0)
    parser.add_argument("--min-chars-per-transcribed-minute", type=float, default=120.0)
    parser.add_argument("--skip-decode-duration", action="store_true")
    args = parser.parse_args()

    source_audio = Path(args.source_audio).expanduser().resolve()
    segments_json = Path(args.segments_json).expanduser().resolve()
    transcript = Path(args.transcript).expanduser().resolve()
    output = Path(args.output).expanduser().resolve()

    segments = load_segments(segments_json)
    ffprobe_estimated_duration = ffprobe_duration(args.ffmpeg, source_audio)
    decoded_duration = 0.0 if args.skip_decode_duration else ffmpeg_decoded_duration(args.ffmpeg, source_audio)
    duration = decoded_duration or ffprobe_estimated_duration
    transcript_text = transcript.read_text(encoding="utf-8") if transcript.exists() else ""
    transcript_chars = len("".join(transcript_text.split()))
    max_end = max((float(segment.get("end") or 0.0) for segment in segments), default=0.0)
    first_start = min((float(segment.get("start") or 0.0) for segment in segments), default=0.0)
    coverage_gap = max(0.0, duration - max_end)
    transcribed_minutes = max(max_end - first_start, 1.0) / 60.0
    chars_per_transcribed_minute = transcript_chars / transcribed_minutes
    low_words, total_words = count_low_confidence_words(segments, args.word_confidence_threshold)
    low_word_ratio = (low_words / total_words) if total_words else 0.0

    warnings: list[str] = []
    if coverage_gap > args.coverage_gap_warning_seconds:
        warnings.append(
            f"Coverage gap is {coverage_gap:.1f}s. Check whether the audio tail is silence/corrupt or missing transcription."
        )
    if chars_per_transcribed_minute < args.min_chars_per_transcribed_minute:
        warnings.append(
            f"Transcript density is {chars_per_transcribed_minute:.1f} chars/min, below {args.min_chars_per_transcribed_minute:.1f}."
        )
    if low_word_ratio > 0.15:
        warnings.append(f"Low-confidence word ratio is {low_word_ratio:.1%}; prioritize manual/Gemini review.")

    lines = [
        f"# Transcript Quality Audit: {source_audio.name}",
        "",
        f"- Source audio: {source_audio}",
        f"- Segments JSON: {segments_json}",
        f"- Transcript: {transcript}",
        f"- ffprobe estimated duration: {ffprobe_estimated_duration:.2f}s ({timestamp(ffprobe_estimated_duration)})",
        f"- Decoded audio duration: {decoded_duration:.2f}s ({timestamp(decoded_duration)})",
        f"- Audit duration used: {duration:.2f}s ({timestamp(duration)})",
        f"- First segment start: {first_start:.2f}s ({timestamp(first_start)})",
        f"- Last segment end: {max_end:.2f}s ({timestamp(max_end)})",
        f"- Tail coverage gap: {coverage_gap:.2f}s",
        f"- Segment count: {len(segments)}",
        f"- Transcript non-space characters: {transcript_chars}",
        f"- Transcript density: {chars_per_transcribed_minute:.1f} chars/transcribed minute",
        f"- Low-confidence words: {low_words}/{total_words} ({low_word_ratio:.1%})",
        "",
        "## Warnings",
        "",
    ]
    if warnings:
        lines.extend(f"- {warning}" for warning in warnings)
    else:
        lines.append("- None triggered by this audit.")

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    print(f"Transcript quality audit written to: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
