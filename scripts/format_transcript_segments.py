#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def timestamp(seconds: float) -> str:
    whole = int(max(0.0, seconds))
    hours, rem = divmod(whole, 3600)
    minutes, secs = divmod(rem, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def marked_text(segment: dict[str, Any], word_confidence_threshold: float) -> str:
    words = segment.get("words") or []
    if not words:
        return str(segment.get("text", "")).strip()

    pieces: list[str] = []
    for word in words:
        token = str(word.get("word", ""))
        probability = word.get("probability")
        if isinstance(probability, int | float) and probability < word_confidence_threshold:
            pieces.append(f"[unclear:{token}]")
        else:
            pieces.append(token)
    return "".join(pieces).strip()


def load_segments(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    segments = data.get("segments")
    if not isinstance(segments, list):
        raise ValueError(f"No segments list found in {path}")
    return [segment for segment in segments if isinstance(segment, dict)]


def main() -> int:
    parser = argparse.ArgumentParser(description="Format segment JSON as a timestamped review transcript.")
    parser.add_argument("--input-json", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--source-name", required=True)
    parser.add_argument("--word-confidence-threshold", type=float, default=0.25)
    parser.add_argument("--segment-logprob-threshold", type=float, default=-1.0)
    parser.add_argument("--no-speech-threshold", type=float, default=0.9)
    args = parser.parse_args()

    input_json = Path(args.input_json).expanduser().resolve()
    output = Path(args.output).expanduser().resolve()
    segments = load_segments(input_json)

    lines = [
        f"# Timestamped Review Transcript: {args.source_name}",
        "",
        f"- Source JSON: {input_json}",
        f"- Low-confidence word threshold: {args.word_confidence_threshold}",
        "- `[unclear:...]` marks words with low model confidence; review these manually.",
        "",
    ]

    for segment in segments:
        text = marked_text(segment, args.word_confidence_threshold)
        if not text:
            continue

        flags: list[str] = []
        avg_logprob = segment.get("avg_logprob")
        no_speech_prob = segment.get("no_speech_prob")
        if isinstance(avg_logprob, int | float) and avg_logprob < args.segment_logprob_threshold:
            flags.append("low-logprob")
        if isinstance(no_speech_prob, int | float) and no_speech_prob > args.no_speech_threshold:
            flags.append("possible-noise")

        start = timestamp(float(segment.get("start", 0.0)))
        end = timestamp(float(segment.get("end", 0.0)))
        suffix = f" ({', '.join(flags)})" if flags else ""
        lines.append(f"[{start} - {end}]{suffix} {text}")

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    print(f"Timestamped review transcript written to: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
