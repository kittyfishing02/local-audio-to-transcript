#!/usr/bin/env python3
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

SUPPORTED_EXTENSIONS = {".mp3", ".m4a", ".mp4", ".wav", ".aac", ".mov", ".flac", ".ogg"}
LANGUAGE_ALIASES = {
    "auto": "auto",
    "none": "none",
    "english": "English",
    "en": "en",
    "chinese": "Chinese",
    "mandarin": "Mandarin",
    "zh": "zh",
}


def safe_stem(path: Path) -> str:
    stem = re.sub(r"[^\w\-.]+", "_", path.stem, flags=re.UNICODE).strip("._-")
    return stem or "audio"


def run_command(cmd: list[str]) -> None:
    print("\n$ " + " ".join(cmd))
    result = subprocess.run(cmd)
    if result.returncode != 0:
        raise RuntimeError(f"Command failed with exit code {result.returncode}: {' '.join(cmd)}")


def run_capture(cmd: list[str]) -> str:
    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    return (result.stdout or "") + (result.stderr or "")


def resolve_ffprobe(ffmpeg: str) -> str:
    ffmpeg_path = Path(ffmpeg)
    sibling = ffmpeg_path.with_name("ffprobe")
    if sibling.exists():
        return str(sibling)
    return shutil.which("ffprobe") or "ffprobe"


def audio_duration_seconds(ffmpeg: str, source: Path) -> float:
    ffprobe = resolve_ffprobe(ffmpeg)
    output = run_capture([
        ffprobe,
        "-hide_banner",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(source),
    ])
    for line in output.splitlines():
        try:
            return float(line.strip())
        except ValueError:
            continue
    return 0.0


def non_silent_seconds(ffmpeg: str, source: Path, noise_db: str = "-45dB", min_silence: float = 2.0) -> float:
    duration = audio_duration_seconds(ffmpeg, source)
    if duration <= 0:
        return 0.0

    output = run_capture([
        ffmpeg,
        "-hide_banner",
        "-i",
        str(source),
        "-af",
        f"silencedetect=noise={noise_db}:d={min_silence}",
        "-f",
        "null",
        "-",
    ])
    silence_total = 0.0
    for match in re.finditer(r"silence_duration:\s*([0-9.]+)", output):
        silence_total += float(match.group(1))
    return max(0.0, duration - silence_total)


def looks_under_transcribed(
    *,
    text: str,
    chunk: Path,
    ffmpeg: str,
    min_chars_per_speech_minute: float,
    min_non_silent_seconds_for_check: float,
) -> tuple[bool, str]:
    non_silent = non_silent_seconds(ffmpeg, chunk)
    if non_silent < min_non_silent_seconds_for_check:
        return False, f"non-silent audio {non_silent:.1f}s below check threshold"

    expected_min_chars = int((non_silent / 60.0) * min_chars_per_speech_minute)
    actual_chars = len(text.strip())
    if actual_chars < expected_min_chars:
        return True, (
            f"text too short for detected audio: {actual_chars} chars, "
            f"expected at least {expected_min_chars} chars from {non_silent:.1f}s non-silent audio"
        )

    return False, f"coverage OK: {actual_chars} chars for {non_silent:.1f}s non-silent audio"


def find_input_files(input_dir: Path, input_file: str | None = None) -> list[Path]:
    if input_file:
        requested = Path(input_file).expanduser()
        source = requested if requested.is_absolute() else input_dir / requested
        if not source.exists():
            raise FileNotFoundError(f"Input file not found: {source}")
        if not source.is_file() or source.suffix.lower() not in SUPPORTED_EXTENSIONS:
            raise ValueError(
                f"Input file must be one of: {', '.join(sorted(SUPPORTED_EXTENSIONS))}"
            )
        return [source]

    return [
        p for p in sorted(input_dir.iterdir())
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS
    ]


def normalize_language(language: str) -> str:
    cleaned = language.strip()
    if not cleaned:
        return "auto"
    return LANGUAGE_ALIASES.get(cleaned.lower(), cleaned)


def split_audio(ffmpeg: str, source: Path, chunk_dir: Path, base_name: str, segment_seconds: int) -> list[Path]:
    chunk_dir.mkdir(parents=True, exist_ok=True)

    for old in chunk_dir.glob(f"{base_name}_part*.mp3"):
        old.unlink()

    output_pattern = chunk_dir / f"{base_name}_part%03d.mp3"

    cmd = [
        ffmpeg,
        "-y",
        "-i", str(source),
        "-map", "0:a",
        "-vn",
        "-c:a", "libmp3lame",
        "-q:a", "2",
        "-f", "segment",
        "-segment_time", str(segment_seconds),
        "-segment_format", "mp3",
        str(output_pattern),
    ]
    run_command(cmd)

    chunks = sorted(chunk_dir.glob(f"{base_name}_part*.mp3"))
    if not chunks:
        raise RuntimeError(f"No chunks created for {source.name}. Check whether the file has an audio stream.")
    return chunks


def split_retry_chunks(ffmpeg: str, source: Path, retry_dir: Path, segment_seconds: int) -> list[Path]:
    retry_dir.mkdir(parents=True, exist_ok=True)
    for old in retry_dir.glob("retry_part*.mp3"):
        old.unlink()

    output_pattern = retry_dir / "retry_part%03d.mp3"
    cmd = [
        ffmpeg,
        "-y",
        "-i", str(source),
        "-map", "0:a",
        "-vn",
        "-c:a", "libmp3lame",
        "-q:a", "2",
        "-f", "segment",
        "-segment_time", str(segment_seconds),
        "-segment_format", "mp3",
        str(output_pattern),
    ]
    run_command(cmd)
    chunks = sorted(retry_dir.glob("retry_part*.mp3"))
    if not chunks:
        raise RuntimeError(f"No retry chunks created for {source.name}")
    return chunks


def transcribe_one_chunk(model: Any, chunk: Path, options: dict[str, Any]) -> str:
    result = model.transcribe(str(chunk), **options)
    return str(result.get("text", "")).strip()


def transcribe_chunks(
    chunks: list[Path],
    transcript_parts_dir: Path,
    model: str,
    task: str,
    language: str,
    force: bool,
    no_speech_threshold: float,
    logprob_threshold: float,
    compression_ratio_threshold: float,
    condition_on_previous_text: bool,
    initial_prompt: str | None,
    ffmpeg: str,
    fallback_language: str,
    coverage_check: bool,
    min_chars_per_speech_minute: float,
    min_non_silent_seconds_for_check: float,
    retry_segment_seconds: int,
    beam_size: int | None,
    best_of: int | None,
    patience: float | None,
) -> list[Path]:
    transcript_parts_dir.mkdir(parents=True, exist_ok=True)
    txt_files: list[Path] = []
    pending_chunks: list[tuple[Path, Path]] = []

    for chunk in chunks:
        expected_txt = transcript_parts_dir / f"{chunk.stem}.txt"
        txt_files.append(expected_txt)

        if expected_txt.exists() and expected_txt.stat().st_size > 0 and not force:
            print(f"Skipping existing transcript: {expected_txt}")
            continue

        pending_chunks.append((chunk, expected_txt))

    if not pending_chunks:
        return txt_files

    print(f"Loading Whisper model once: {model}")
    import whisper

    whisper_model: Any = whisper.load_model(model)
    normalized_language = normalize_language(language)
    transcribe_options: dict[str, Any] = {
        "task": task,
        "fp16": False,
        "condition_on_previous_text": condition_on_previous_text,
        "no_speech_threshold": no_speech_threshold,
        "logprob_threshold": logprob_threshold,
        "compression_ratio_threshold": compression_ratio_threshold,
        "temperature": 0,
    }
    if initial_prompt:
        transcribe_options["initial_prompt"] = initial_prompt
    if beam_size:
        transcribe_options["beam_size"] = beam_size
    if best_of:
        transcribe_options["best_of"] = best_of
    if patience:
        transcribe_options["patience"] = patience
    if normalized_language.lower() not in {"auto", "none"} and task == "transcribe":
        transcribe_options["language"] = normalized_language

    fallback_language = normalize_language(fallback_language)

    for chunk, expected_txt in pending_chunks:
        print(f"\nTranscribing chunk with loaded model: {chunk.name}")
        text = transcribe_one_chunk(whisper_model, chunk, transcribe_options)

        if coverage_check:
            under_transcribed, reason = looks_under_transcribed(
                text=text,
                chunk=chunk,
                ffmpeg=ffmpeg,
                min_chars_per_speech_minute=min_chars_per_speech_minute,
                min_non_silent_seconds_for_check=min_non_silent_seconds_for_check,
            )
            print(f"Coverage check for {chunk.name}: {reason}")

            if under_transcribed:
                retry_options = dict(transcribe_options)
                if task == "transcribe" and fallback_language.lower() not in {"", "auto", "none"}:
                    retry_options["language"] = fallback_language
                retry_options["condition_on_previous_text"] = False
                retry_options["no_speech_threshold"] = min(no_speech_threshold, 0.2)
                retry_options["logprob_threshold"] = min(logprob_threshold, -2.0)
                retry_options["compression_ratio_threshold"] = max(compression_ratio_threshold, 2.8)

                print(f"Retrying {chunk.name} in {retry_segment_seconds}s subchunks due to low coverage.")
                with tempfile.TemporaryDirectory(prefix=f"{chunk.stem}_retry_") as tmp:
                    retry_chunks = split_retry_chunks(
                        ffmpeg=ffmpeg,
                        source=chunk,
                        retry_dir=Path(tmp),
                        segment_seconds=retry_segment_seconds,
                    )
                    retry_texts = [
                        transcribe_one_chunk(whisper_model, retry_chunk, retry_options)
                        for retry_chunk in retry_chunks
                    ]
                retry_text = "\n".join(t for t in retry_texts if t.strip()).strip()

                if len(retry_text) > len(text):
                    print(
                        f"Retry improved {chunk.name}: {len(text)} chars -> {len(retry_text)} chars."
                    )
                    text = retry_text
                else:
                    print(
                        f"Retry did not improve {chunk.name}: keeping original {len(text)} chars."
                    )

        expected_txt.write_text(text + "\n", encoding="utf-8")
        print(f"Transcript written to: {expected_txt}")

    return txt_files


def combine_transcripts(txt_files: list[Path], final_path: Path, original_name: str) -> None:
    final_path.parent.mkdir(parents=True, exist_ok=True)

    with final_path.open("w", encoding="utf-8") as out:
        out.write(f"# Transcript: {original_name}\n\n")
        for txt in txt_files:
            out.write(f"\n\n## {txt.stem}\n\n")
            content = txt.read_text(encoding="utf-8", errors="replace").strip()
            out.write(content)
            out.write("\n")

    print(f"\nCombined transcript written to: {final_path}")


def main() -> int:
    parser = argparse.ArgumentParser(description="End-to-end local Whisper transcription workflow.")
    parser.add_argument("--input-dir", required=True)
    parser.add_argument("--input-file", help="Optional single file to process, relative to input-dir or absolute.")
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--model", default="small")
    parser.add_argument("--task", choices=["transcribe", "translate"], default="transcribe")
    parser.add_argument("--language", default="auto")
    parser.add_argument("--segment-seconds", type=int, default=600)
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument("--force", action="store_true", help="Regenerate existing chunk transcripts.")
    parser.add_argument("--no-speech-threshold", type=float, default=0.2)
    parser.add_argument("--logprob-threshold", type=float, default=-2.0)
    parser.add_argument("--compression-ratio-threshold", type=float, default=2.8)
    parser.add_argument("--condition-on-previous-text", choices=["true", "false"], default="false")
    parser.add_argument("--initial-prompt", default="")
    parser.add_argument("--fallback-language", default="")
    parser.add_argument("--coverage-check", choices=["true", "false"], default="true")
    parser.add_argument("--min-chars-per-speech-minute", type=float, default=120.0)
    parser.add_argument("--min-non-silent-seconds-for-check", type=float, default=45.0)
    parser.add_argument("--retry-segment-seconds", type=int, default=120)
    parser.add_argument("--beam-size", type=int, default=5)
    parser.add_argument("--best-of", type=int, default=5)
    parser.add_argument("--patience", type=float, default=1.0)
    args = parser.parse_args()

    input_dir = Path(args.input_dir).expanduser().resolve()
    output_dir = Path(args.output_dir).expanduser().resolve()

    input_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    if not shutil.which(args.ffmpeg) and not Path(args.ffmpeg).exists():
        print(f"ERROR: ffmpeg not found at {args.ffmpeg}", file=sys.stderr)
        return 1

    try:
        files = find_input_files(input_dir, args.input_file)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if not files:
        print("ERROR: No supported audio/video files found.")
        print(f"Put files into: {input_dir}")
        print(f"Supported extensions: {', '.join(sorted(SUPPORTED_EXTENSIONS))}")
        return 1

    print(f"Found {len(files)} file(s):")
    for file in files:
        print(f" - {file.name}")

    for source in files:
        base_name = safe_stem(source)
        job_dir = output_dir / base_name
        chunk_dir = job_dir / "chunks"
        transcript_parts_dir = job_dir / "transcript_parts"
        final_path = job_dir / f"{base_name}_full_transcript.txt"

        print("\n" + "=" * 80)
        print(f"Processing: {source.name}")
        print("=" * 80)

        try:
            chunks = split_audio(
                ffmpeg=args.ffmpeg,
                source=source,
                chunk_dir=chunk_dir,
                base_name=base_name,
                segment_seconds=args.segment_seconds,
            )

            print(f"Created {len(chunks)} chunk(s).")

            txt_files = transcribe_chunks(
                chunks=chunks,
                transcript_parts_dir=transcript_parts_dir,
                model=args.model,
                task=args.task,
                language=args.language,
                force=args.force,
                no_speech_threshold=args.no_speech_threshold,
                logprob_threshold=args.logprob_threshold,
                compression_ratio_threshold=args.compression_ratio_threshold,
                condition_on_previous_text=args.condition_on_previous_text == "true",
                initial_prompt=args.initial_prompt.strip() or None,
                ffmpeg=args.ffmpeg,
                fallback_language=args.fallback_language,
                coverage_check=args.coverage_check == "true",
                min_chars_per_speech_minute=args.min_chars_per_speech_minute,
                min_non_silent_seconds_for_check=args.min_non_silent_seconds_for_check,
                retry_segment_seconds=args.retry_segment_seconds,
                beam_size=args.beam_size,
                best_of=args.best_of,
                patience=args.patience,
            )

            combine_transcripts(
                txt_files=txt_files,
                final_path=final_path,
                original_name=source.name,
            )

        except Exception as exc:
            print(f"\nERROR while processing {source.name}: {exc}", file=sys.stderr)
            return 1

    print("\nAll files processed successfully.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
