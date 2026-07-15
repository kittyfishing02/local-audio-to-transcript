#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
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
DEFAULT_MODEL_LOAD_TIMEOUT_SECONDS = 600
FASTER_WHISPER_REPOS = {
    "tiny.en": "Systran/faster-whisper-tiny.en",
    "tiny": "Systran/faster-whisper-tiny",
    "base.en": "Systran/faster-whisper-base.en",
    "base": "Systran/faster-whisper-base",
    "small.en": "Systran/faster-whisper-small.en",
    "small": "Systran/faster-whisper-small",
    "medium.en": "Systran/faster-whisper-medium.en",
    "medium": "Systran/faster-whisper-medium",
    "large-v1": "Systran/faster-whisper-large-v1",
    "large-v2": "Systran/faster-whisper-large-v2",
    "large-v3": "Systran/faster-whisper-large-v3",
    "large": "Systran/faster-whisper-large-v3",
    "distil-large-v2": "Systran/faster-distil-whisper-large-v2",
    "distil-medium.en": "Systran/faster-distil-whisper-medium.en",
    "distil-small.en": "Systran/faster-distil-whisper-small.en",
    "distil-large-v3": "Systran/faster-distil-whisper-large-v3",
    "distil-large-v3.5": "distil-whisper/distil-large-v3.5-ct2",
    "large-v3-turbo": "mobiuslabsgmbh/faster-whisper-large-v3-turbo",
    "turbo": "mobiuslabsgmbh/faster-whisper-large-v3-turbo",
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


def resolve_ffprobe(ffmpeg: str) -> str:
    ffmpeg_path = Path(ffmpeg)
    sibling = ffmpeg_path.with_name("ffprobe")
    if sibling.exists():
        return str(sibling)
    return shutil.which("ffprobe") or "ffprobe"


def ffprobe_duration(ffmpeg: str, source: Path) -> float:
    result = subprocess.run(
        [
            resolve_ffprobe(ffmpeg),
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


def write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content.rstrip() + "\n", encoding="utf-8")


def cache_dir_for_repo(repo_id: str) -> Path:
    return Path.home() / ".cache" / "huggingface" / "hub" / f"models--{repo_id.replace('/', '--')}"


def faster_whisper_model_cached(model_name: str) -> bool:
    if "/" in model_name:
        repo_id = model_name
    else:
        repo_id = FASTER_WHISPER_REPOS.get(model_name, f"Systran/faster-whisper-{model_name}")
    cache_dir = cache_dir_for_repo(repo_id)
    snapshots = cache_dir / "snapshots"
    if not snapshots.exists():
        return False
    required_names = {"model.bin", "config.json", "tokenizer.json"}
    found = {p.name for p in snapshots.rglob("*") if p.is_file() and p.stat().st_size > 0}
    return required_names.issubset(found)


def format_timestamp(seconds: float) -> str:
    seconds = max(0.0, seconds)
    millis = int(round((seconds - int(seconds)) * 1000))
    whole = int(seconds)
    hours, remainder = divmod(whole, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}.{millis:03d}"


def transcript_from_segments(source_name: str, model_name: str, segments: list[dict[str, Any]]) -> str:
    lines = [f"# Transcript: {source_name}", "", f"## faster_whisper_{model_name}", ""]
    for segment in segments:
        text = str(segment["text"]).strip()
        if not text:
            continue
        start = format_timestamp(float(segment["start"]))
        end = format_timestamp(float(segment["end"]))
        lines.append(f"[{start} - {end}] {text}")
    return "\n".join(lines)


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
    vad_threshold: float,
    compute_type: str,
    cpu_threads: int,
    num_workers: int,
    model_load_timeout_seconds: int,
    local_files_only: bool,
) -> None:
    from faster_whisper import WhisperModel
    import signal

    base_name = safe_stem(source)
    job_dir = output_dir / base_name
    safe_model = model_name.replace("-", "_")
    raw_path = job_dir / f"{base_name}_most_accurate_raw_transcript.txt"
    json_path = job_dir / f"{base_name}_faster_whisper_{safe_model}_segments.json"
    notes_path = job_dir / f"{base_name}_quality_notes.md"

    if raw_path.exists() and raw_path.stat().st_size > 0 and not force:
        print(f"Skipping existing faster-whisper transcript: {raw_path}")
        return

    if local_files_only and not faster_whisper_model_cached(model_name):
        raise RuntimeError(
            f"faster-whisper model '{model_name}' is not cached locally. "
            "Run once with FASTER_WHISPER_DOWNLOAD=1 to download it, or use "
            "ASR_ENGINE=stable-ts as the no-download fallback."
        )

    job_dir.mkdir(parents=True, exist_ok=True)
    prepared_source = prepare_audio(ffmpeg, source, job_dir, base_name, force)
    normalized_language = normalize_language(language)

    def timeout_handler(signum: int, frame: Any) -> None:
        raise TimeoutError(
            f"Timed out loading faster-whisper model '{model_name}' after "
            f"{model_load_timeout_seconds}s. The first run may be downloading from Hugging Face."
        )

    print(f"Loading faster-whisper model: {model_name}")
    old_handler = signal.signal(signal.SIGALRM, timeout_handler)
    signal.alarm(model_load_timeout_seconds)
    try:
        model = WhisperModel(
            model_name,
            device="cpu",
            compute_type=compute_type,
            cpu_threads=cpu_threads,
            num_workers=num_workers,
            local_files_only=local_files_only,
        )
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, old_handler)

    start_time = time.time()
    print(f"Transcribing with faster-whisper: {prepared_source}")
    segments_iter, info = model.transcribe(
        str(prepared_source),
        language=normalized_language,
        task=task,
        beam_size=beam_size,
        best_of=beam_size,
        patience=1.0,
        temperature=0.0,
        condition_on_previous_text=False,
        initial_prompt=initial_prompt.strip() or None,
        vad_filter=True,
        vad_parameters={
            "threshold": vad_threshold,
            "min_silence_duration_ms": 500,
            "speech_pad_ms": 400,
        },
        word_timestamps=False,
    )

    segments: list[dict[str, Any]] = []
    for segment in segments_iter:
        item = {
            "id": segment.id,
            "start": segment.start,
            "end": segment.end,
            "text": segment.text,
            "avg_logprob": segment.avg_logprob,
            "no_speech_prob": segment.no_speech_prob,
            "compression_ratio": segment.compression_ratio,
        }
        segments.append(item)
        print(f"[{format_timestamp(segment.start)} - {format_timestamp(segment.end)}] {segment.text.strip()}")

    elapsed = time.time() - start_time
    transcript = transcript_from_segments(source.name, model_name, segments)
    write_text(raw_path, transcript)
    json_path.write_text(
        json.dumps(
            {
                "source": str(source),
                "model": model_name,
                "language": getattr(info, "language", None),
                "language_probability": getattr(info, "language_probability", None),
                "duration": getattr(info, "duration", None),
                "segments": segments,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    duration = ffprobe_duration(ffmpeg, prepared_source)
    realtime_factor = elapsed / duration if duration > 0 else 0.0
    notes = [
        f"# Quality Notes: {source.name}",
        "",
        "- Engine: faster-whisper",
        f"- Model: {model_name}",
        f"- Language requested: {language}",
        f"- Language detected: {getattr(info, 'language', None)}",
        "- VAD filter: enabled",
        f"- Beam size: {beam_size}",
        f"- Compute type: {compute_type}",
        f"- CPU threads: {cpu_threads}",
        f"- Audio duration seconds: {duration:.2f}",
        f"- Prepared audio: {prepared_source}",
        f"- Runtime seconds: {elapsed:.2f}",
        f"- Runtime/audio ratio: {realtime_factor:.2f}x",
        f"- Segment count: {len(segments)}",
        f"- Raw transcript characters: {len(transcript)}",
        f"- Raw transcript: {raw_path}",
        f"- Segment JSON: {json_path}",
        "",
        "This path is optimized for faster local transcription while preserving large-v3 quality. Use Gemini-style cleanup for speaker labels and final meeting reconstruction.",
    ]
    write_text(notes_path, "\n".join(notes))

    print(f"Faster-whisper transcript written to: {raw_path}")
    print(f"Faster-whisper segments written to: {json_path}")
    print(f"Quality notes written to: {notes_path}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Fast high-quality faster-whisper transcription workflow.")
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
    parser.add_argument("--vad-threshold", type=float, default=0.35)
    parser.add_argument("--compute-type", default="int8")
    parser.add_argument("--cpu-threads", type=int, default=0)
    parser.add_argument("--num-workers", type=int, default=1)
    parser.add_argument(
        "--model-load-timeout-seconds",
        type=int,
        default=int(os.environ.get("MODEL_LOAD_TIMEOUT_SECONDS", DEFAULT_MODEL_LOAD_TIMEOUT_SECONDS)),
    )
    parser.add_argument("--local-files-only", action="store_true")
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
        print(f"Fast high-quality processing: {source.name}")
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
                vad_threshold=args.vad_threshold,
                compute_type=args.compute_type,
                cpu_threads=args.cpu_threads,
                num_workers=args.num_workers,
                model_load_timeout_seconds=args.model_load_timeout_seconds,
                local_files_only=args.local_files_only,
            )
        except Exception as exc:
            print(f"ERROR while processing {source.name}: {exc}", file=sys.stderr)
            return 1

    print("\nAll files processed successfully.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
