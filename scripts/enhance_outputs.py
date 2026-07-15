#!/usr/bin/env python3
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

SUPPORTED_EXTENSIONS = {".mp3", ".m4a", ".mp4", ".wav", ".aac", ".mov", ".flac", ".ogg"}


def safe_stem(path: Path) -> str:
    stem = re.sub(r"[^\w\-.]+", "_", path.stem, flags=re.UNICODE).strip("._-")
    return stem or "audio"


def resolve_jobs(output_dir: Path, input_file: str | None, raw_suffix: str) -> list[tuple[str, Path, Path]]:
    if input_file:
        source = Path(input_file).expanduser()
        if source.suffix.lower() not in SUPPORTED_EXTENSIONS:
            raise ValueError(f"Input file must be one of: {', '.join(sorted(SUPPORTED_EXTENSIONS))}")
        stem = safe_stem(source)
        job_dir = output_dir / stem
        transcript = job_dir / f"{stem}{raw_suffix}"
        return [(source.name, job_dir, transcript)]

    jobs: list[tuple[str, Path, Path]] = []
    for transcript in sorted(output_dir.glob(f"*/*{raw_suffix}")):
        stem = transcript.name.removesuffix(raw_suffix)
        jobs.append((f"{stem}.mp3", transcript.parent, transcript))
    return jobs


def main() -> int:
    parser = argparse.ArgumentParser(description="Create web cleanup packages for completed transcription outputs.")
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--input-file", help="Optional single source file to enhance.")
    parser.add_argument("--gemini-model", help="Deprecated; ignored. API cleanup has been removed.")
    parser.add_argument("--style-reference", help="Optional Gemini-style transcript sample path.")
    parser.add_argument("--raw-suffix", default="_full_transcript.txt")
    parser.add_argument("--output-prefix", help="Optional output prefix for single-file enhancement.")
    parser.add_argument("--allow-missing-api-key", action="store_true")
    args = parser.parse_args()

    output_dir = Path(args.output_dir).expanduser().resolve()

    try:
        jobs = resolve_jobs(output_dir, args.input_file, args.raw_suffix)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if not jobs:
        print(f"ERROR: No full transcript files found under {output_dir}", file=sys.stderr)
        return 1

    for source_name, job_dir, transcript in jobs:
        if not transcript.exists():
            print(f"ERROR: Expected raw transcript not found: {transcript}", file=sys.stderr)
            return 1

        cmd = [
            sys.executable,
            "scripts/enhance_transcript.py",
            "--input",
            str(transcript),
            "--output-dir",
            str(job_dir),
            "--source-name",
            source_name,
            "--provider",
            "web",
        ]
        if args.gemini_model:
            cmd.extend(["--gemini-model", args.gemini_model])
        if args.style_reference:
            cmd.extend(["--style-reference", args.style_reference])
        if args.output_prefix:
            cmd.extend(["--output-prefix", args.output_prefix])
        if args.allow_missing_api_key:
            cmd.append("--allow-missing-api-key")
        print("\n$ " + " ".join(cmd), flush=True)
        result = subprocess.run(cmd)
        if result.returncode != 0:
            return result.returncode

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
