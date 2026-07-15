#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

SUPPORTED_EXTENSIONS = {".mp3", ".m4a", ".mp4", ".wav", ".aac", ".mov", ".flac", ".ogg"}
LANGUAGE_ALIASES = {
    "auto": None,
    "none": None,
    "english": "en",
    "en": "en",
    "chinese": "zh",
    "mandarin": "zh",
    "zh": "zh",
}


def safe_stem(path: Path) -> str:
    stem = re.sub(r"[^\w\-.]+", "_", path.stem, flags=re.UNICODE).strip("._-")
    return stem or "audio"


def normalize_language(language: str) -> str | None:
    cleaned = language.strip()
    if not cleaned:
        return None
    return LANGUAGE_ALIASES.get(cleaned.lower(), cleaned)


def find_input_files(input_dir: Path, input_file: str | None = None) -> list[Path]:
    if input_file:
        requested = Path(input_file).expanduser()
        source = requested if requested.is_absolute() else input_dir / requested
        if not source.exists():
            raise FileNotFoundError(f"Input file not found: {source}")
        if not source.is_file() or source.suffix.lower() not in SUPPORTED_EXTENSIONS:
            raise ValueError(f"Input file must be one of: {', '.join(sorted(SUPPORTED_EXTENSIONS))}")
        return [source]

    return [
        p for p in sorted(input_dir.iterdir())
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS
    ]


def ffprobe_duration(ffmpeg: str, source: Path) -> float:
    ffprobe = str(Path(ffmpeg).with_name("ffprobe")) if Path(ffmpeg).exists() else "ffprobe"
    if not Path(ffprobe).exists():
        ffprobe = shutil.which("ffprobe") or "ffprobe"

    result = subprocess.run(
        [
            ffprobe,
            "-hide_banner",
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
    for line in (result.stdout + result.stderr).splitlines():
        try:
            return float(line.strip())
        except ValueError:
            continue
    return 0.0


def write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content.rstrip() + "\n", encoding="utf-8")


def run_command(cmd: list[str]) -> None:
    print("\n$ " + " ".join(cmd))
    result = subprocess.run(cmd)
    if result.returncode != 0:
        raise RuntimeError(f"Command failed with exit code {result.returncode}: {' '.join(cmd)}")


def prepare_audio(ffmpeg: str, source: Path, job_dir: Path, base_name: str, force: bool) -> Path:
    prepared_dir = job_dir / "prepared_audio"
    prepared_dir.mkdir(parents=True, exist_ok=True)
    prepared = prepared_dir / f"{base_name}_16k_mono.wav"
    if prepared.exists() and prepared.stat().st_size > 0 and not force:
        print(f"Using existing prepared audio: {prepared}")
        return prepared

    cmd = [
        ffmpeg,
        "-hide_banner",
        "-y",
        "-i",
        str(source),
        "-map",
        "0:a",
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        str(prepared),
    ]
    run_command(cmd)
    return prepared


def transcribe_source(
    *,
    source: Path,
    output_dir: Path,
    model_name: str,
    language: str,
    task: str,
    initial_prompt: str,
    ffmpeg: str,
    force: bool,
    beam_size: int,
    best_of: int,
    patience: float,
    vad_threshold: float,
) -> None:
    import stable_whisper

    base_name = safe_stem(source)
    job_dir = output_dir / base_name
    safe_model = model_name.replace("-", "_")
    raw_path = job_dir / f"{base_name}_most_accurate_raw_transcript.txt"
    stable_path = job_dir / f"{base_name}_stable_ts_{safe_model}_transcript.txt"
    json_path = job_dir / f"{base_name}_stable_ts_{safe_model}_result.json"
    notes_path = job_dir / f"{base_name}_quality_notes.md"

    if raw_path.exists() and raw_path.stat().st_size > 0 and not force:
        print(f"Skipping existing most-accurate transcript: {raw_path}")
        return

    job_dir.mkdir(parents=True, exist_ok=True)
    prepared_source = prepare_audio(ffmpeg, source, job_dir, base_name, force)

    print(f"Loading stable-ts Whisper model: {model_name}")
    model = stable_whisper.load_model(model_name)
    normalized_language = normalize_language(language)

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
    if normalized_language and task == "transcribe":
        options["language"] = normalized_language
    if initial_prompt.strip():
        options["initial_prompt"] = initial_prompt.strip()

    print(f"Transcribing with stable-ts: {prepared_source}")
    result = model.transcribe(str(prepared_source), **options)
    text = str(result.text).strip()

    transcript = f"# Transcript: {source.name}\n\n## stable_ts_{model_name}\n\n{text}"
    write_text(raw_path, transcript)
    write_text(stable_path, transcript)

    result_data = result.to_dict() if hasattr(result, "to_dict") else {"text": text}
    json_path.write_text(json.dumps(result_data, ensure_ascii=False, indent=2), encoding="utf-8")

    duration = ffprobe_duration(ffmpeg, prepared_source)
    notes = [
        f"# Quality Notes: {source.name}",
        "",
        "- Engine: stable-ts",
        f"- Model: {model_name}",
        f"- Language: {language}",
        "- VAD/silence suppression: enabled",
        f"- Beam size: {beam_size}",
        f"- Best of: {best_of}",
        f"- Patience: {patience}",
        f"- Audio duration seconds: {duration:.2f}",
        f"- Prepared audio: {prepared_source}",
        f"- Raw transcript characters: {len(text)}",
        f"- Raw transcript: {raw_path}",
        f"- Stable-ts JSON: {json_path}",
        "",
        "This is still ASR output. Use Gemini-style cleanup for speaker labels, punctuation, and meeting reconstruction.",
    ]
    write_text(notes_path, "\n".join(notes))

    print(f"Most-accurate raw transcript written to: {raw_path}")
    print(f"Stable-ts JSON written to: {json_path}")
    print(f"Quality notes written to: {notes_path}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Most-accurate stable-ts transcription workflow.")
    parser.add_argument("--input-dir", required=True)
    parser.add_argument("--input-file")
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--model", default="large-v3")
    parser.add_argument("--task", choices=["transcribe", "translate"], default="transcribe")
    parser.add_argument("--language", default="auto")
    parser.add_argument("--initial-prompt", default="")
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--beam-size", type=int, default=5)
    parser.add_argument("--best-of", type=int, default=5)
    parser.add_argument("--patience", type=float, default=1.0)
    parser.add_argument("--vad-threshold", type=float, default=0.35)
    args = parser.parse_args()

    input_dir = Path(args.input_dir).expanduser().resolve()
    output_dir = Path(args.output_dir).expanduser().resolve()
    input_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    try:
        files = find_input_files(input_dir, args.input_file)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if not files:
        print("ERROR: No supported audio/video files found.", file=sys.stderr)
        return 1

    for source in files:
        print("\n" + "=" * 80)
        print(f"Most-accurate processing: {source.name}")
        print("=" * 80)
        try:
            transcribe_source(
                source=source,
                output_dir=output_dir,
                model_name=args.model,
                language=args.language,
                task=args.task,
                initial_prompt=args.initial_prompt,
                ffmpeg=args.ffmpeg,
                force=args.force,
                beam_size=args.beam_size,
                best_of=args.best_of,
                patience=args.patience,
                vad_threshold=args.vad_threshold,
            )
        except Exception as exc:
            print(f"ERROR while processing {source.name}: {exc}", file=sys.stderr)
            return 1

    print("\nAll files processed successfully.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
