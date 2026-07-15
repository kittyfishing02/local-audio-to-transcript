#!/usr/bin/env python3
from __future__ import annotations

import argparse
import re
from pathlib import Path


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content.rstrip() + "\n", encoding="utf-8")


def append_section(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.stat().st_size > 0:
        existing = path.read_text(encoding="utf-8", errors="replace").rstrip()
        path.write_text(existing + "\n\n" + content.rstrip() + "\n", encoding="utf-8")
    else:
        write_text(path, content)


def split_sections(raw: str) -> list[tuple[str, str]]:
    matches = list(re.finditer(r"(?m)^##\s+(.+?)\s*$", raw))
    if not matches:
        return [("full_transcript", raw)]

    sections: list[tuple[str, str]] = []
    for index, match in enumerate(matches):
        title = match.group(1).strip()
        start = match.end()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(raw)
        sections.append((title, raw[start:end].strip()))
    return sections


def trim_reference(text: str, limit: int = 12000) -> str:
    text = text.strip()
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + "\n\n[reference truncated for prompt size]"


def clean_section_prompt(title: str, text: str, style_reference: str = "") -> str:
    reference_block = ""
    if style_reference.strip():
        reference_block = f"""
Style and quality reference:
```markdown
{trim_reference(style_reference)}
```

Use the reference only as formatting/quality guidance. Do not copy facts from it unless they are also supported by the raw transcript section.
"""

    return f"""You are reconstructing a meeting transcript from noisy Whisper output.

Task:
- Rewrite this transcript section into a Gemini-quality readable meeting transcript.
- Preserve the actual meaning. Do not invent decisions, speakers, numbers, dates, or facts.
- Use Traditional Chinese for Mandarin content.
- Preserve English names, company names, banking terms, product names, and acronyms.
- Preserve recognizable terms such as drawdown notice, settle, T-2, value date, CBC, Jojo, Cindy, Jane, Vivian.
- Remove obvious Whisper hallucinations such as repeated filler, repeated greetings, repeated single words, and duplicated lines.
- Add Speaker A/B/C labels only when strongly implied by turn-taking or names in the raw transcript.
- If the speaker is uncertain, use "Speaker" and do not assign a name.
- Mark uncertain words as [unclear] instead of guessing.
- Keep important questions and answers.
- Keep timestamps only when they are useful for locating the conversation.
{reference_block}

Section: {title}

Raw transcript:
```text
{text}
```

Return only the cleaned transcript section in Markdown."""


def summary_prompt(cleaned: str) -> str:
    return f"""Create a concise meeting summary from this cleaned transcript.

Requirements:
- Use Traditional Chinese.
- Preserve English business/banking terms where they are naturally used.
- Include: purpose, key discussion points, decisions/constraints, open questions, and follow-ups.
- Do not invent facts.
- If something is unclear, mark it as [unclear].

Cleaned transcript:
```markdown
{cleaned}
```

Return only the meeting summary in Markdown."""


def action_items_prompt(cleaned: str) -> str:
    return f"""Extract action items from this cleaned transcript.

Requirements:
- Use Traditional Chinese.
- Format as a Markdown table with columns: Owner, Action item, Context, Due date.
- If owner or due date is not stated, write "TBD".
- Do not invent action items.

Cleaned transcript:
```markdown
{cleaned}
```

Return only the action item table."""


def cleanup_prompt(source_name: str, raw_copy: Path, style_reference: str) -> str:
    reference_section = ""
    if style_reference.strip():
        reference_section = f"""
Use this Gemini sample as the target style and quality bar:
```markdown
{trim_reference(style_reference)}
```
"""

    return f"""# Web Cleanup Prompt: {source_name}

Use this prompt in ChatGPT or Gemini web while signed in with your normal account.

Attach or paste this raw transcript file:

```text
{raw_copy}
```

Prompt to paste into ChatGPT or Gemini:

```text
You are reconstructing a noisy local Whisper/stable-ts meeting transcript into a Gemini-quality transcript.

Rules:
- Use Traditional Chinese for Mandarin content.
- Preserve English terms, company names, person names, acronyms, and banking/compliance terms.
- Preserve terms such as drawdown notice, settle, T-2, value date, CBC, Jojo, Cindy, Jane, Vivian.
- Add Speaker A/B/C labels only when supported by the transcript context.
- Do not invent decisions, speakers, dates, amounts, numbers, or action items.
- If a word is uncertain, write [unclear].
- Remove obvious ASR hallucinations, unrelated outro text, duplicated phrases, and repeated filler.
- Keep the full meeting flow; do not summarize instead of transcribing.
- Return:
  1. Cleaned Transcript
  2. Meeting Summary
  3. Key Terms / Names To Verify
  4. Action Items table

{reference_section}

Now clean the attached raw transcript.
```
"""


def computer_use_instructions(
    *,
    source_name: str,
    raw_copy: Path,
    prompt_path: Path,
    cleaned_path: Path,
    summary_path: Path,
    actions_path: Path,
) -> str:
    return f"""# Computer Use Cleanup Instructions: {source_name}

This workflow no longer calls Gemini API and does not require an API token.

Use Codex Computer Use with your already logged-in ChatGPT or Gemini web session.

Important boundary:
- Uploading or pasting the transcript into ChatGPT/Gemini sends meeting content to that third-party service.
- Codex should ask for confirmation immediately before submitting/pasting/uploading the transcript.
- Login, captcha, session expiry, file-size limits, and UI changes may require user help.

Inputs:
- Raw transcript copy: `{raw_copy}`
- Prompt: `{prompt_path}`

Save the web result into:
- Cleaned transcript: `{cleaned_path}`
- Meeting summary: `{summary_path}`
- Action items: `{actions_path}`

Recommended Computer Use steps:
1. Open the user's logged-in ChatGPT or Gemini page in Chrome/Safari.
2. Start a new chat.
3. Paste the cleanup prompt from `{prompt_path}`.
4. Attach `{raw_copy}` if the UI supports upload; otherwise paste transcript chunks.
5. Submit after user confirms third-party transmission.
6. Wait for the output to finish.
7. Save the response sections into the output files above.
"""


def write_web_cleanup_package(
    *,
    raw_path: Path,
    output_dir: Path,
    source_name: str,
    stem: str,
    style_reference: str,
) -> None:
    package_dir = output_dir / "web_cleanup"
    raw_copy = package_dir / f"{stem}_raw_transcript_for_web.txt"
    prompt_path = package_dir / f"{stem}_web_cleanup_prompt.md"
    instructions_path = package_dir / f"{stem}_computer_use_instructions.md"
    cleaned_path = output_dir / f"{stem}_gemini_style_transcript.md"
    summary_path = output_dir / f"{stem}_gemini_style_summary.md"
    actions_path = output_dir / f"{stem}_action_items.md"
    notes_path = output_dir / f"{stem}_quality_notes.md"

    write_text(raw_copy, read_text(raw_path))
    write_text(prompt_path, cleanup_prompt(source_name, raw_copy, style_reference))
    write_text(
        instructions_path,
        computer_use_instructions(
            source_name=source_name,
            raw_copy=raw_copy,
            prompt_path=prompt_path,
            cleaned_path=cleaned_path,
            summary_path=summary_path,
            actions_path=actions_path,
        ),
    )
    append_section(
        notes_path,
        "\n".join(
            [
                f"## Web Cleanup Notes: {source_name}",
                "",
                "- API cleanup is disabled by design; this workflow uses ChatGPT/Gemini web login plus Codex Computer Use.",
                f"- Raw transcript: {raw_path}",
                f"- Web transcript copy: {raw_copy}",
                f"- Cleanup prompt: {prompt_path}",
                f"- Computer Use instructions: {instructions_path}",
                f"- Cleaned transcript target: {cleaned_path}",
                f"- Meeting summary target: {summary_path}",
                f"- Action items target: {actions_path}",
                f"- Style reference: {'provided' if style_reference.strip() else 'none'}",
                "",
                "Before Codex submits the transcript into a web UI, confirm that the meeting content may be sent to that service.",
            ]
        ),
    )

    print("Web cleanup package written; no API token required.")
    print(f"Raw transcript copy written to: {raw_copy}")
    print(f"Cleanup prompt written to: {prompt_path}")
    print(f"Computer Use instructions written to: {instructions_path}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Create web-login cleanup package for raw Whisper transcripts.")
    parser.add_argument("--input", required=True, help="Raw Whisper full transcript path.")
    parser.add_argument("--output-dir", required=True, help="Output job directory.")
    parser.add_argument("--source-name", required=True, help="Original source filename.")
    parser.add_argument("--provider", choices=["web"], default="web")
    parser.add_argument("--gemini-model", help="Deprecated; ignored. API cleanup has been removed.")
    parser.add_argument("--style-reference", help="Optional Gemini-style transcript sample path.")
    parser.add_argument("--output-prefix", help="Optional output file prefix; defaults to input transcript stem.")
    parser.add_argument("--allow-missing-api-key", action="store_true", help="Deprecated; ignored.")
    args = parser.parse_args()

    raw_path = Path(args.input).expanduser().resolve()
    output_dir = Path(args.output_dir).expanduser().resolve()
    stem = args.output_prefix or raw_path.name.replace("_full_transcript.txt", "").replace("_most_accurate_raw_transcript.txt", "")
    style_reference = ""
    if args.style_reference:
        style_reference = read_text(Path(args.style_reference).expanduser().resolve())

    write_web_cleanup_package(
        raw_path=raw_path,
        output_dir=output_dir,
        source_name=args.source_name,
        stem=stem,
        style_reference=style_reference,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
