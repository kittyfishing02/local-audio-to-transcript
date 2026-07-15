# General Transcription Workflow

Use this workflow for any future meeting or audio file. The canonical local
pipeline is:

```text
/Users/vivian/Documents/codex_transcription_workflow
```

Default behavior is one named file at a time with `INPUT_FILE=<filename>`.
Do not run broad input-folder sweeps for normal use.

## 1. Prepare Input

Put or copy the source file into:

```text
/Users/vivian/Documents/codex_transcription_workflow/input/
```

Supported formats:

```text
.mp3 .m4a .mp4 .wav .aac .mov .flac .ogg
```

Before transcription, the named-file wrapper verifies the file exists and prints
the duration with `ffprobe` so runtime expectations are visible.

## 2. Choose Transcription Mode

From the workflow folder:

```bash
cd /Users/vivian/Documents/codex_transcription_workflow
```

Daily balanced mode, recommended for routine use:

```bash
INPUT_FILE=meeting.m4a MODE=balanced scripts/run_named_meeting.sh
```

This maps to:

```bash
MOST_ACCURATE=1 ASR_ENGINE=faster-whisper MODEL=large-v3-turbo LANGUAGE=Chinese INPUT_FILE=meeting.m4a ./run_transcribe.sh
```

Highest accuracy mode, for "most accurate" requests:

```bash
INPUT_FILE=meeting.m4a MODE=max_accuracy scripts/run_named_meeting.sh
```

This maps to:

```bash
ASR_ENGINE=stable-ts MODEL=large-v3 MOST_ACCURATE=1 LANGUAGE=Chinese INPUT_FILE=meeting.m4a ./run_transcribe.sh
```

Cleanup-only mode, when ASR already exists and the web cleanup package needs to
be regenerated:

```bash
INPUT_FILE=meeting.m4a MODE=cleanup_only scripts/run_named_meeting.sh
```

This maps to:

```bash
CLEANUP_ONLY=1 MOST_ACCURATE=1 INPUT_FILE=meeting.m4a ./run_transcribe.sh
```

The `MOST_ACCURATE=1` flag tells the cleanup scripts to reuse the normal
high-accuracy raw transcript file, `<stem>_most_accurate_raw_transcript.txt`.

English source audio:

```bash
INPUT_FILE=meeting.m4a LANGUAGE=English MODE=balanced scripts/run_named_meeting.sh
```

For English-to-Chinese output, transcribe first with `LANGUAGE=English`, then use
ChatGPT web cleanup or translation. Whisper's built-in translate task translates
to English, not Chinese.

For finance and banking meetings, preserve English acronyms and terms in the
cleaned transcript instead of over-translating them.

## 3. Local Output Contract

Expect outputs under:

```text
output/<stem>/
```

After a full high-accuracy run, the important files are:

```text
output/<stem>/<stem>_most_accurate_raw_transcript.txt
output/<stem>/<stem>_quality_audit.md
output/<stem>/<stem>_timestamped_review_transcript.md
output/<stem>/<stem>_targeted_retry_report.md
output/<stem>/web_cleanup/<stem>_web_cleanup_prompt.md
output/<stem>/web_cleanup/<stem>_raw_transcript_for_web.txt
output/<stem>/web_cleanup/<stem>_computer_use_instructions.md
output/<stem>/chatgpt_handoff/<stem>_chatgpt_cleanup_prompt.md
```

## 4. Cleanup And Review

Use Safari for ChatGPT web handoff unless a different destination is explicitly
approved.

1. Open ChatGPT web in Safari.
2. Paste the generated cleanup prompt.
3. Paste the raw transcript, or upload the raw transcript text file if paste
   fails.
4. Save the ChatGPT response into:

```text
output/<stem>/<stem>_chatgpt_full_response.md
output/<stem>/<stem>_gemini_style_transcript.md
output/<stem>/<stem>_gemini_style_summary.md
output/<stem>/<stem>_action_items.md
```

If ChatGPT formatting is incomplete, ask once to reformat into:

```text
1. Cleaned Transcript
2. Meeting Summary
3. Key Terms / Names To Verify
4. Action Items table
```

Important data boundary: pasting or uploading transcript content to ChatGPT,
Gemini, or any other web LLM sends meeting content to that third-party service.
Get explicit approval for the exact file and destination before submission unless
the user has already pre-approved that exact file and destination.

## Test Checklist

Dry-run/path safety:

```bash
MODE=balanced scripts/run_named_meeting.sh
```

Expected result: the wrapper refuses to run because `INPUT_FILE` is missing.

Short-file balanced smoke test:

```bash
INPUT_FILE=short_sample.m4a MODE=balanced scripts/run_named_meeting.sh
```

Expected result: `output/short_sample/` exists and includes the web cleanup
package.

Max-accuracy regression:

```bash
INPUT_FILE=short_sample.m4a MODE=max_accuracy scripts/run_named_meeting.sh
```

Expected result: stable-ts output, timestamped review transcript, quality audit,
and targeted retry report are present when stable-ts JSON is available.

Cleanup-only regeneration:

```bash
INPUT_FILE=short_sample.m4a MODE=cleanup_only scripts/run_named_meeting.sh
```

Expected result: web cleanup and ChatGPT handoff files regenerate without
rerunning ASR.

Browser handoff checklist:

```text
Safari opens ChatGPT web.
The cleanup prompt and transcript can be submitted after approval.
The response can be split into full response, transcript, summary, and action items files.
```
