#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

LANGUAGE_ALIASES = {
    "auto": None,
    "none": None,
    "english": "en",
    "en": "en",
    "chinese": "zh",
    "mandarin": "zh",
    "zh": "zh",
}


@dataclass
class RetryInterval:
    start: float
    end: float
    flagged_ranges: list[tuple[float, float]]
    reasons: set[str]
    original_texts: list[str]

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)


def safe_stem(path: Path) -> str:
    stem = re.sub(r"[^\w\-.]+", "_", path.stem, flags=re.UNICODE).strip("._-")
    return stem or "audio"


def timestamp(seconds: float) -> str:
    whole = int(max(0.0, seconds))
    hours, rem = divmod(whole, 3600)
    minutes, secs = divmod(rem, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def normalize_language(language: str) -> str | None:
    cleaned = language.strip()
    if not cleaned:
        return None
    return LANGUAGE_ALIASES.get(cleaned.lower(), cleaned)


def load_segments(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    segments = data.get("segments")
    if not isinstance(segments, list):
        raise ValueError(f"No segments list found in {path}")
    return [segment for segment in segments if isinstance(segment, dict)]


def segment_reasons(
    segment: dict[str, Any],
    *,
    word_confidence_threshold: float,
    min_low_confidence_words: int,
    low_confidence_ratio: float,
    segment_logprob_threshold: float,
    no_speech_threshold: float,
    compression_ratio_threshold: float,
) -> set[str]:
    reasons: set[str] = set()

    words = segment.get("words") or []
    if isinstance(words, list) and words:
        probabilities = [
            word.get("probability")
            for word in words
            if isinstance(word, dict) and isinstance(word.get("probability"), int | float)
        ]
        if probabilities:
            low_count = sum(1 for probability in probabilities if probability < word_confidence_threshold)
            if low_count >= min_low_confidence_words:
                reasons.add(f"{low_count} low-confidence words")
            if low_count / len(probabilities) >= low_confidence_ratio:
                reasons.add(f"{low_count}/{len(probabilities)} low-confidence words")

    avg_logprob = segment.get("avg_logprob")
    if isinstance(avg_logprob, int | float) and avg_logprob < segment_logprob_threshold:
        reasons.add(f"avg_logprob {avg_logprob:.2f}")

    no_speech_prob = segment.get("no_speech_prob")
    text = str(segment.get("text") or "").strip()
    if text and isinstance(no_speech_prob, int | float) and no_speech_prob > no_speech_threshold:
        reasons.add(f"no_speech_prob {no_speech_prob:.2f}")

    compression_ratio = segment.get("compression_ratio")
    if isinstance(compression_ratio, int | float) and compression_ratio > compression_ratio_threshold:
        reasons.add(f"compression_ratio {compression_ratio:.2f}")

    return reasons


def select_intervals(
    segments: list[dict[str, Any]],
    *,
    pad_seconds: float,
    context_before_seconds: float,
    context_after_seconds: float,
    merge_gap_seconds: float,
    max_total_seconds: float,
    **reason_kwargs: Any,
) -> tuple[list[RetryInterval], int, float]:
    intervals: list[RetryInterval] = []
    flagged_count = 0

    for segment in segments:
        reasons = segment_reasons(segment, **reason_kwargs)
        if not reasons:
            continue

        try:
            start = float(segment.get("start", 0.0))
            end = float(segment.get("end", start))
        except (TypeError, ValueError):
            continue
        if end <= start:
            continue

        flagged_count += 1
        flagged_start = start
        flagged_end = end
        intervals.append(
            RetryInterval(
                start=max(0.0, start - pad_seconds - context_before_seconds),
                end=end + pad_seconds + context_after_seconds,
                flagged_ranges=[(flagged_start, flagged_end)],
                reasons=reasons,
                original_texts=[str(segment.get("text") or "").strip()],
            )
        )

    if not intervals:
        return [], flagged_count, 0.0

    intervals.sort(key=lambda item: item.start)
    merged: list[RetryInterval] = []
    for interval in intervals:
        if not merged or interval.start > merged[-1].end + merge_gap_seconds:
            merged.append(interval)
            continue
        merged[-1].end = max(merged[-1].end, interval.end)
        merged[-1].flagged_ranges.extend(interval.flagged_ranges)
        merged[-1].reasons.update(interval.reasons)
        merged[-1].original_texts.extend(text for text in interval.original_texts if text)

    selected: list[RetryInterval] = []
    total_seconds = 0.0
    for interval in merged:
        if max_total_seconds > 0 and total_seconds + interval.duration > max_total_seconds:
            break
        selected.append(interval)
        total_seconds += interval.duration

    return selected, flagged_count, total_seconds


def run_command(cmd: list[str]) -> None:
    print("$ " + " ".join(cmd))
    result = subprocess.run(cmd)
    if result.returncode != 0:
        raise RuntimeError(f"Command failed with exit code {result.returncode}: {' '.join(cmd)}")


def extract_interval(ffmpeg: str, source_audio: Path, output: Path, interval: RetryInterval) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    run_command(
        [
            ffmpeg,
            "-hide_banner",
            "-y",
            "-ss",
            f"{interval.start:.3f}",
            "-t",
            f"{interval.duration:.3f}",
            "-i",
            str(source_audio),
            "-map",
            "0:a",
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            str(output),
        ]
    )


def transcribe_clip(
    model: Any,
    clip_path: Path,
    *,
    language: str,
    task: str,
    initial_prompt: str,
    beam_size: int,
    best_of: int,
    patience: float,
    vad_threshold: float,
) -> tuple[str, dict[str, Any]]:
    options: dict[str, Any] = {
        "task": task,
        "verbose": False,
        "temperature": 0.0,
        "compression_ratio_threshold": 2.8,
        "logprob_threshold": -2.0,
        "no_speech_threshold": 0.2,
        "condition_on_previous_text": False,
        "word_timestamps": True,
        "suppress_silence": True,
        "vad": True,
        "vad_threshold": vad_threshold,
        "regroup": True,
        "beam_size": beam_size,
        "best_of": best_of,
        "patience": patience,
    }
    normalized_language = normalize_language(language)
    if normalized_language and task == "transcribe":
        options["language"] = normalized_language
    if initial_prompt.strip():
        options["initial_prompt"] = initial_prompt.strip()

    result = model.transcribe(str(clip_path), **options)
    text = str(result.text).strip()
    data = result.to_dict() if hasattr(result, "to_dict") else {"text": text}
    return text, data


def overlaps(start: float, end: float, ranges: list[tuple[float, float]]) -> bool:
    return any(start < range_end and end > range_start for range_start, range_end in ranges)


def focus_text_from_result(result_data: dict[str, Any], clip_start: float, ranges: list[tuple[float, float]]) -> str:
    segments = result_data.get("segments")
    if not isinstance(segments, list):
        return str(result_data.get("text") or "").strip()

    focused: list[str] = []
    for segment in segments:
        if not isinstance(segment, dict):
            continue
        try:
            absolute_start = clip_start + float(segment.get("start", 0.0))
            absolute_end = clip_start + float(segment.get("end", absolute_start))
        except (TypeError, ValueError):
            continue
        if overlaps(absolute_start, absolute_end, ranges):
            text = str(segment.get("text") or "").strip()
            if text:
                focused.append(text)
    return "".join(focused).strip()


def write_report(
    *,
    report_path: Path,
    source_audio: Path,
    segments_json: Path,
    output_json: Path,
    model_name: str,
    flagged_count: int,
    selected: list[RetryInterval],
    retried: list[dict[str, Any]],
) -> None:
    lines = [
        f"# Targeted Retry Report: {source_audio.name}",
        "",
        f"- Source audio: {source_audio}",
        f"- Source segments JSON: {segments_json}",
        f"- Retry model: {model_name}",
        f"- Flagged original segments: {flagged_count}",
        f"- Retried merged intervals: {len(selected)}",
        f"- Retry JSON: {output_json}",
        "",
        "This file is a review aid. It does not overwrite the main transcript.",
        "",
    ]

    if not retried:
        lines.append("No suspicious intervals met the retry thresholds.")
    else:
        for item in retried:
            flagged_ranges = ", ".join(
                f"{timestamp(start)}-{timestamp(end)}" for start, end in item["flagged_ranges"]
            )
            lines.extend(
                [
                    f"## Context {timestamp(item['start'])} - {timestamp(item['end'])}",
                    "",
                    f"- Flagged window(s): {flagged_ranges}",
                    f"- Reasons: {', '.join(item['reasons'])}",
                    f"- Original: {item['original_text'] or '[empty]'}",
                    f"- Retry focus: {item['retry_focus_text'] or '[empty]'}",
                    f"- Retry full context: {item['retry_text'] or '[empty]'}",
                    "",
                ]
            )

    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Retry only suspicious low-confidence ASR intervals.")
    parser.add_argument("--source-audio", required=True)
    parser.add_argument("--segments-json", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--model", default="large-v3")
    parser.add_argument("--language", default="auto")
    parser.add_argument("--task", choices=["transcribe", "translate"], default="transcribe")
    parser.add_argument("--initial-prompt", default="")
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--word-confidence-threshold", type=float, default=0.25)
    parser.add_argument("--min-low-confidence-words", type=int, default=2)
    parser.add_argument("--low-confidence-ratio", type=float, default=0.34)
    parser.add_argument("--segment-logprob-threshold", type=float, default=-1.0)
    parser.add_argument("--no-speech-threshold", type=float, default=0.9)
    parser.add_argument("--compression-ratio-threshold", type=float, default=2.6)
    parser.add_argument("--pad-seconds", type=float, default=1.0)
    parser.add_argument("--context-before-seconds", type=float, default=8.0)
    parser.add_argument("--context-after-seconds", type=float, default=4.0)
    parser.add_argument("--merge-gap-seconds", type=float, default=1.0)
    parser.add_argument("--max-total-seconds", type=float, default=300.0)
    parser.add_argument("--beam-size", type=int, default=5)
    parser.add_argument("--best-of", type=int, default=5)
    parser.add_argument("--patience", type=float, default=1.0)
    parser.add_argument("--vad-threshold", type=float, default=0.35)
    args = parser.parse_args()

    source_audio = Path(args.source_audio).expanduser().resolve()
    segments_json = Path(args.segments_json).expanduser().resolve()
    output_dir = Path(args.output_dir).expanduser().resolve()
    base_name = safe_stem(source_audio)
    job_dir = output_dir / base_name
    retry_dir = job_dir / "targeted_retry"
    output_json = job_dir / f"{base_name}_targeted_retry_segments.json"
    report_path = job_dir / f"{base_name}_targeted_retry_report.md"

    if report_path.exists() and output_json.exists() and not args.force:
        print(f"Skipping existing targeted retry report: {report_path}")
        return 0

    if not source_audio.exists():
        print(f"ERROR: source audio not found: {source_audio}", file=sys.stderr)
        return 1
    if not segments_json.exists():
        print(f"ERROR: segments JSON not found: {segments_json}", file=sys.stderr)
        return 1

    segments = load_segments(segments_json)
    selected, flagged_count, selected_seconds = select_intervals(
        segments,
        pad_seconds=args.pad_seconds,
        context_before_seconds=args.context_before_seconds,
        context_after_seconds=args.context_after_seconds,
        merge_gap_seconds=args.merge_gap_seconds,
        max_total_seconds=args.max_total_seconds,
        word_confidence_threshold=args.word_confidence_threshold,
        min_low_confidence_words=args.min_low_confidence_words,
        low_confidence_ratio=args.low_confidence_ratio,
        segment_logprob_threshold=args.segment_logprob_threshold,
        no_speech_threshold=args.no_speech_threshold,
        compression_ratio_threshold=args.compression_ratio_threshold,
    )

    print(f"Flagged original segments: {flagged_count}")
    print(f"Selected merged intervals: {len(selected)}")
    print(f"Selected retry seconds: {selected_seconds:.2f}")

    retried: list[dict[str, Any]] = []
    if selected:
        import stable_whisper

        print(f"Loading retry model: {args.model}")
        model = stable_whisper.load_model(args.model)
        for index, interval in enumerate(selected, start=1):
            clip_path = retry_dir / f"{base_name}_retry_{index:03d}_{interval.start:.2f}_{interval.end:.2f}.wav"
            extract_interval(args.ffmpeg, source_audio, clip_path, interval)
            retry_text, retry_data = transcribe_clip(
                model,
                clip_path,
                language=args.language,
                task=args.task,
                initial_prompt=args.initial_prompt,
                beam_size=args.beam_size,
                best_of=args.best_of,
                patience=args.patience,
                vad_threshold=args.vad_threshold,
            )
            retry_focus_text = focus_text_from_result(retry_data, interval.start, interval.flagged_ranges)
            retried.append(
                {
                    "start": interval.start,
                    "end": interval.end,
                    "duration": interval.duration,
                    "flagged_ranges": interval.flagged_ranges,
                    "reasons": sorted(interval.reasons),
                    "original_text": " / ".join(text for text in interval.original_texts if text),
                    "retry_focus_text": retry_focus_text,
                    "retry_text": retry_text,
                    "clip_path": str(clip_path),
                    "result": retry_data,
                }
            )

    output_json.parent.mkdir(parents=True, exist_ok=True)
    output_json.write_text(json.dumps(retried, ensure_ascii=False, indent=2), encoding="utf-8")
    write_report(
        report_path=report_path,
        source_audio=source_audio,
        segments_json=segments_json,
        output_json=output_json,
        model_name=args.model,
        flagged_count=flagged_count,
        selected=selected,
        retried=retried,
    )
    print(f"Targeted retry JSON written to: {output_json}")
    print(f"Targeted retry report written to: {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
