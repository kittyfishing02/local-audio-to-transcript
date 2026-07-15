# Local Whisper Transcription Workflow for Codex

This project gives Codex a deterministic end-to-end workflow:

1. Put `.mp3`, `.m4a`, `.mp4`, `.wav`, `.aac`, `.mov`, `.flac`, or `.ogg` files into `input/`
2. Run one command
3. The script will:
   - create a clean local Python virtual environment
   - avoid Anaconda
   - use Homebrew `ffmpeg`
   - split long audio into 10-minute MP3 chunks
   - transcribe each chunk with OpenAI Whisper
   - check whether each chunk transcript is plausible for the amount of detected speech
   - automatically retry under-transcribed chunks in shorter subchunks
   - combine the transcript into one full text file
   - create a ChatGPT/Codex handoff prompt for cleanup through web login
   - create a Computer Use cleanup package for ChatGPT/Gemini web login without API tokens
   - optionally run a faster high-quality `faster-whisper` path with VAD segmentation
   - optionally run a maximum-slow `stable-ts` fallback path
   - save everything under `output/`

## First-time setup

Open Terminal or Codex terminal in this folder and run:

```bash
chmod +x run_transcribe.sh
chmod +x scripts/run_named_meeting.sh
./run_transcribe.sh
```

## Recommended general workflow

For routine future meetings, use the named-file wrapper instead of running the
whole input folder. It requires `INPUT_FILE`, prints the file duration with
`ffprobe`, and refuses to run when the named file is missing.

Daily balanced mode, recommended for normal use:

```bash
INPUT_FILE=meeting.m4a MODE=balanced scripts/run_named_meeting.sh
```

Highest accuracy mode, for "most accurate" requests:

```bash
INPUT_FILE=meeting.m4a MODE=max_accuracy scripts/run_named_meeting.sh
```

Cleanup-only mode, when the transcript already exists and you only need to
regenerate the web cleanup / ChatGPT handoff package:

```bash
INPUT_FILE=meeting.m4a MODE=cleanup_only scripts/run_named_meeting.sh
```

Cleanup-only uses the high-accuracy raw transcript file created by the normal
named-file workflow.

The wrapper defaults to `LANGUAGE=Chinese`. Use `LANGUAGE=English` for English
source audio:

```bash
INPUT_FILE=meeting.m4a LANGUAGE=English MODE=balanced scripts/run_named_meeting.sh
```

See `GENERAL_TRANSCRIPTION_WORKFLOW.md` for the reusable end-to-end checklist,
Safari ChatGPT handoff steps, and output contract. The advanced environment
variable controls below remain available for exceptions.

## Normal usage

1. Put audio/video files into `input/`
2. Run:

```bash
./run_transcribe.sh
```

The script will ask for:

- transcript language: auto-detect, English, Chinese, or custom
- accuracy/speed: fast draft, balanced, recommended quality, maximum accuracy, or custom model
- whether to regenerate existing chunk transcripts when old `.txt` files already exist

Recommended for most English meetings:

```bash
./run_transcribe.sh
```

Then choose `English` and `Recommended quality: turbo`.

For maximum accuracy regardless of time, choose `Maximum accuracy: large-v3`.

For the recommended high-quality local path, including audio preprocessing, `faster-whisper`, `large-v3-turbo`, VAD segmentation, and web cleanup handoff:

```bash
INPUT_FILE=dow623.mp3 MOST_ACCURATE=1 LANGUAGE=Chinese FORCE=1 ./run_transcribe.sh
```

This is now the default high-quality path because `large-v3-turbo` is much faster than full `large-v3` while keeping quality close enough for first-pass meeting transcripts. For maximum accuracy regardless of time, force full `large-v3`:

```bash
INPUT_FILE=dow623.mp3 MOST_ACCURATE=1 MODEL=large-v3 LANGUAGE=Chinese FORCE=1 ./run_transcribe.sh
```

To force the older, slower stable-ts path:

```bash
INPUT_FILE=dow623.mp3 MOST_ACCURATE=1 ASR_ENGINE=stable-ts LANGUAGE=Chinese FORCE=1 ./run_transcribe.sh
```

By default, the workflow will not silently wait on a missing faster-whisper model download. To download the recommended turbo model once, run:

```bash
FASTER_WHISPER_DOWNLOAD=1 INPUT_FILE=meeting.mp3 MOST_ACCURATE=1 LANGUAGE=Chinese FORCE=1 ./run_transcribe.sh
```

After the model is cached locally, later runs avoid that download. If Hugging Face download is slow or blocked, use the already-installed stable-ts fallback:

```bash
ASR_ENGINE=stable-ts INPUT_FILE=meeting.mp3 MOST_ACCURATE=1 LANGUAGE=Chinese FORCE=1 ./run_transcribe.sh
```

When `MOST_ACCURATE=1` uses faster-whisper and the model is not cached locally, the workflow fails fast and automatically falls back to stable-ts with the cached `large-v3` model by default. Disable fallback only when you want strict faster-whisper behavior:

```bash
AUTO_FALLBACK=0 INPUT_FILE=meeting.mp3 MOST_ACCURATE=1 LANGUAGE=Chinese FORCE=1 ./run_transcribe.sh
```

## Output

For each input file, you will get:

```text
output/<filename>/
├── chunks/
│   ├── <filename>_part000.mp3
│   ├── <filename>_part001.mp3
│   └── ...
├── transcript_parts/
│   ├── <filename>_part000.txt
│   ├── <filename>_part001.txt
│   └── ...
└── <filename>_full_transcript.txt
```

If web cleanup is enabled, you will also get a package for ChatGPT/Gemini web login:

```text
output/<filename>/
├── web_cleanup/
│   ├── <filename>_raw_transcript_for_web.txt
│   ├── <filename>_web_cleanup_prompt.md
│   └── <filename>_computer_use_instructions.md
├── <filename>_gemini_style_transcript.md      # target path after web cleanup
├── <filename>_gemini_style_summary.md         # target path after web cleanup
├── <filename>_action_items.md                 # target path after web cleanup
└── <filename>_quality_notes.md
```

The `gemini_style_*` filenames are kept for compatibility and mean "Gemini-style cleaned output"; they are produced through web login / Computer Use, not through a Gemini API token.

The workflow automatically creates a timestamped review transcript when stable-ts JSON is available. For existing stable-ts JSON outputs, create one manually with:

```bash
python scripts/format_transcript_segments.py \
  --input-json output/googlek/googlek_stable_ts_large_v3_result.json \
  --output output/googlek/googlek_timestamped_review_transcript.md \
  --source-name googlek.mp3
```

When `MOST_ACCURATE=1` is used, the workflow also runs a bounded targeted retry review on suspicious low-confidence stable-ts segments when stable-ts JSON is available. This does not overwrite the main transcript. It writes:

```text
output/<filename>/
├── <filename>_targeted_retry_report.md
├── <filename>_targeted_retry_segments.json
└── <filename>_quality_audit.md
```

The audit file reports audio duration, last transcript timestamp, tail coverage gap, transcript density, and low-confidence word ratio. The retry report uses a context window around suspicious segments so short clips do not lose conversational context; the report still separates the focused suspicious window from the full context transcript.

For an existing stable-ts JSON output, run the targeted retry manually:

```bash
python scripts/retry_low_confidence_segments.py \
  --source-audio input/googlek.mp3 \
  --segments-json output/googlek/googlek_stable_ts_large_v3_result.json \
  --output-dir output \
  --model large-v3 \
  --language Chinese \
  --ffmpeg /opt/homebrew/bin/ffmpeg \
  --max-total-seconds 300
```

Use `MAX_TARGETED_RETRY_SECONDS=0` for no cap, or `TARGETED_RETRY=0` to disable this extra review pass.
Use `TARGETED_RETRY_CONTEXT_BEFORE_SECONDS` and `TARGETED_RETRY_CONTEXT_AFTER_SECONDS` to tune how much conversational context is included around each suspicious window.

By default, the workflow also creates ChatGPT/Codex handoff files:

```text
output/<filename>/chatgpt_handoff/
├── <filename>_raw_transcript_for_chatgpt.txt
├── <filename>_chatgpt_cleanup_prompt.md
└── <filename>_chatgpt_handoff_notes.md
```

## Non-interactive options

You can still set options directly:

```bash
LANGUAGE=English ACCURACY=recommended FORCE=1 ./run_transcribe.sh
```

Accuracy shortcuts:

- `fast`: `base.en` for English, `base` otherwise
- `balanced`: `medium`
- `recommended`: `turbo`
- `maximum`: `large-v3`

You can also pass a Whisper model directly:

```bash
MODEL=large-v3 LANGUAGE=English FORCE=1 ./run_transcribe.sh
```

To process only one file when multiple files are in `input/`:

```bash
INPUT_FILE=essilor.mp3 MODEL=large-v3 LANGUAGE=auto FORCE=1 ./run_transcribe.sh
```

## Missed-speech protection

The workflow includes a coverage check to catch the failure mode where Whisper outputs very little text even though the audio contains speech. This happened on a heated Mandarin/legal meeting where the first 10-minute chunk had audio but Whisper initially produced only a tiny transcript.

Default protections:

- force independent decoding windows with `CONDITION_ON_PREVIOUS_TEXT=false`
- use stricter no-speech and fallback thresholds
- estimate non-silent audio with `ffmpeg silencedetect`
- flag chunks with too little text for the amount of detected speech
- retry flagged chunks in shorter subchunks
- use `FALLBACK_LANGUAGE=Chinese` by default for retry, because this workflow is mostly used for Chinese meetings with English acronyms/names

Default settings:

```bash
NO_SPEECH_THRESHOLD=0.2
LOGPROB_THRESHOLD=-2.0
COMPRESSION_RATIO_THRESHOLD=2.8
CONDITION_ON_PREVIOUS_TEXT=false
COVERAGE_CHECK=true
FALLBACK_LANGUAGE=Chinese
MIN_CHARS_PER_SPEECH_MINUTE=120
MIN_NON_SILENT_SECONDS_FOR_CHECK=45
RETRY_SEGMENT_SECONDS=120
```

For English-only meetings, set:

```bash
INPUT_FILE=meeting.mp3 MODEL=large-v3 LANGUAGE=English FALLBACK_LANGUAGE=English FORCE=1 ./run_transcribe.sh
```

For Chinese meetings with English names/acronyms, use:

```bash
INPUT_FILE=meeting.mp3 MODEL=large-v3 LANGUAGE=Chinese FORCE=1 ./run_transcribe.sh
```

For Chinese meetings where quality matters more than runtime, use:

```bash
INPUT_FILE=meeting.mp3 MOST_ACCURATE=1 LANGUAGE=Chinese FORCE=1 ./run_transcribe.sh
```

Useful engine overrides:

```bash
# Faster default high-quality path: faster-whisper large-v3-turbo
ASR_ENGINE=faster-whisper INPUT_FILE=meeting.mp3 MOST_ACCURATE=1 LANGUAGE=Chinese FORCE=1 ./run_transcribe.sh

# Maximum quality, slower: faster-whisper large-v3
ASR_ENGINE=faster-whisper MODEL=large-v3 INPUT_FILE=meeting.mp3 MOST_ACCURATE=1 LANGUAGE=Chinese FORCE=1 ./run_transcribe.sh

# Slower stable-ts fallback with OpenAI Whisper model
ASR_ENGINE=stable-ts INPUT_FILE=meeting.mp3 MOST_ACCURATE=1 LANGUAGE=Chinese FORCE=1 ./run_transcribe.sh
```

Both high-quality engines first prepare audio as 16 kHz mono WAV under `output/<filename>/prepared_audio/`. This avoids VBR MP3 decoding warnings and gives the ASR engine a consistent input format.

The targeted retry review is deliberately separate from the main transcript because even context-aware reruns can disagree with the original ASR. Treat it as a list of places to inspect during Gemini/ChatGPT cleanup, not as automatic correction.

No local ASR workflow can guarantee literal zero transcription misses. The enforceable standard here is: do not silently accept a chunk when audio exists but the transcript is implausibly short.

## Other open-source options reviewed

Useful GitHub projects for future upgrades:

- `SYSTRAN/faster-whisper`: faster CTranslate2 Whisper implementation, often faster and lower memory than OpenAI Whisper.
- `m-bain/whisperX`: uses faster-whisper, VAD-based segmentation, word alignment, and `condition_on_prev_text=False` by default.
- `jianfch/stable-ts`: adds timestamp stabilization, silence suppression, and optional Silero VAD.

For this workflow, `MOST_ACCURATE=1` now uses faster-whisper `large-v3-turbo` by default for better runtime on Mac CPU. Full `large-v3`, the older OpenAI Whisper chunk path, and stable-ts fallback remain available.

## ChatGPT/Codex handoff

The workflow now creates a ChatGPT-ready cleanup package by default. This is the path to use when you want to leverage ChatGPT login for daily Codex/ChatGPT review, transcript cleanup, Q&A, or interactive debugging without setting up an API key.

After transcription, open:

```text
output/<filename>/chatgpt_handoff/<filename>_chatgpt_cleanup_prompt.md
```

Then:

1. Open ChatGPT while signed in.
2. Upload or paste:

```text
output/<filename>/chatgpt_handoff/<filename>_raw_transcript_for_chatgpt.txt
```

3. Paste the cleanup prompt.
4. Ask follow-up questions in ChatGPT, for example:

```text
Clean this transcript in Traditional Chinese, preserve KYC/FX/acronyms, list action items, and flag uncertain names.
```

To disable this local handoff package:

```bash
CHATGPT_HANDOFF=0 INPUT_FILE=essilor.mp3 MODEL=large-v3 LANGUAGE=auto FORCE=1 ./run_transcribe.sh
```

## Web Cleanup With Computer Use

Whisper creates a raw transcript. Cleanup is now handled through ChatGPT/Gemini web login plus Codex Computer Use, not through API tokens.

```bash
INPUT_FILE=essilor.mp3 MODEL=large-v3 LANGUAGE=auto FORCE=1 CLEANUP=1 ./run_transcribe.sh
```

If the raw transcript already exists and you only want the web cleanup package, skip transcription:

```bash
INPUT_FILE=essilor.mp3 CLEANUP_ONLY=1 ./run_transcribe.sh
```

The raw Whisper transcript is preserved as:

```text
output/essilor/essilor_full_transcript.txt
```

The web cleanup package is written under:

```text
output/essilor/web_cleanup/
output/essilor/web_cleanup/essilor_raw_transcript_for_web.txt
output/essilor/web_cleanup/essilor_web_cleanup_prompt.md
output/essilor/web_cleanup/essilor_computer_use_instructions.md
```

Computer Use should save web results into:

```text
output/essilor/essilor_gemini_style_transcript.md
output/essilor/essilor_gemini_style_summary.md
output/essilor/essilor_action_items.md
output/essilor/essilor_quality_notes.md
```

Important boundary: uploading or pasting transcript content into ChatGPT/Gemini sends meeting content to that third-party service. Codex should ask for confirmation immediately before using Computer Use to submit the transcript.

To use a Gemini/ChatGPT transcript as the style reference:

```bash
INPUT_FILE=dow623.mp3 MOST_ACCURATE=1 LANGUAGE=Chinese FORCE=1 \
STYLE_REFERENCE="/path/to/gemini-reference.txt" ./run_transcribe.sh
```

## English audio that you want translated into Chinese

Run the transcription in English first:

```bash
LANGUAGE=English ACCURACY=recommended FORCE=1 ./run_transcribe.sh
```

Note: Whisper's built-in `translate` task translates into English, not Chinese. For English-to-Chinese translation, first transcribe English, then ask ChatGPT/Codex to translate the transcript into Chinese.
