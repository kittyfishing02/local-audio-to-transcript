#!/usr/bin/env python3
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

SUPPORTED_EXTENSIONS = {".mp3", ".m4a", ".mp4", ".wav", ".aac", ".mov", ".flac", ".ogg"}


def safe_stem(path: Path) -> str:
    stem = re.sub(r"[^\w\-.]+", "_", path.stem, flags=re.UNICODE).strip("._-")
    return stem or "audio"


def write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content.rstrip() + "\n", encoding="utf-8")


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


def build_prompt(source_name: str, raw_copy_name: str) -> str:
    return f"""# ChatGPT/Codex Cleanup Prompt: {source_name}

Use this prompt in ChatGPT after signing in with ChatGPT login.

Attach or paste the raw transcript file:

```text
{raw_copy_name}
```

Prompt:

```text
You are cleaning a noisy local Whisper meeting transcript.

Important rules:
- Use Traditional Chinese for Mandarin content.
- Preserve English terms, product names, company names, person names, acronyms, and banking/compliance terms exactly when recognizable.
- Examples of terms to preserve when present: KYC, KYB, SDQ, Tax ID, AOI, FX, swap point, benchmark, Bloomberg, TaiFX, Citi, Google.
- Do not invent facts, dates, speakers, decisions, numbers, or action items.
- If a word is uncertain, write [unclear] instead of guessing.
- Remove obvious Whisper hallucinations, repeated greetings, repeated single words, duplicated lines, and unrelated outro text.
- Reconstruct the transcript into readable meeting notes while preserving the actual conversation flow.
- Add speaker labels only when strongly implied. If unsure, use Speaker A / Speaker B.

Return four sections:
1. Cleaned Transcript
2. Meeting Summary
3. Key Terms / Names To Verify
4. Action Items, as a table with Owner, Action, Context, Due Date

Now clean the attached raw transcript.
```

Recommended use:

1. Open ChatGPT while signed in.
2. Upload `{raw_copy_name}` or paste its contents.
3. Paste the prompt above.
4. Save ChatGPT's output as the reviewed meeting transcript.

Codex Computer Use can perform steps 1-4 in your logged-in browser after you confirm that the transcript may be sent to ChatGPT.
"""


def main() -> int:
    parser = argparse.ArgumentParser(description="Create ChatGPT/Codex handoff files for completed transcripts.")
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--input-file", help="Optional single source file to prepare.")
    parser.add_argument("--raw-suffix", default="_full_transcript.txt")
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

        stem = transcript.name.removesuffix(args.raw_suffix)
        handoff_dir = job_dir / "chatgpt_handoff"
        raw_copy = handoff_dir / f"{stem}_raw_transcript_for_chatgpt.txt"
        prompt_path = handoff_dir / f"{stem}_chatgpt_cleanup_prompt.md"
        notes_path = handoff_dir / f"{stem}_chatgpt_handoff_notes.md"

        raw_text = transcript.read_text(encoding="utf-8", errors="replace")
        write_text(raw_copy, raw_text)
        write_text(prompt_path, build_prompt(source_name, raw_copy.name))
        write_text(
            notes_path,
            "\n".join(
                [
                    f"# ChatGPT Handoff Notes: {source_name}",
                    "",
                    f"- Raw transcript: {transcript}",
                    f"- ChatGPT-ready transcript copy: {raw_copy}",
                    f"- ChatGPT cleanup prompt: {prompt_path}",
                    "",
                    "This step does not call an API and does not require an API key.",
                    "Use ChatGPT login manually, or ask Codex to use Computer Use to drive your logged-in browser.",
                    "Before Codex uploads or pastes transcript content into ChatGPT, confirm that the meeting content may be sent there.",
                ]
            ),
        )

        print(f"ChatGPT transcript copy written to: {raw_copy}")
        print(f"ChatGPT cleanup prompt written to: {prompt_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
