# Codex Instructions

You are maintaining a local, deterministic audio transcription workflow.

Goal:
Create an end-to-end workflow where the user can drop `.mp3`, `.m4a`, `.mp4`, `.wav`, `.aac`, `.mov`, `.flac`, or `.ogg` files into `input/`, run one command, and receive full Chinese transcripts in `output/`.

Critical constraints:
- Do not rely on Anaconda.
- Do not call `/opt/anaconda3/bin/whisper`.
- Prefer `/opt/homebrew/bin/python3` for the virtual environment.
- Prefer `/opt/homebrew/bin/ffmpeg`.
- Use a project-local `.venv`.
- Use `python -m whisper`, not global `whisper`.
- Automatically split long audio into 10-minute MP3 chunks.
- Automatically transcribe all chunks.
- Automatically combine chunk transcripts.
- Keep outputs organized by source filename.
- Add clear error messages.
- Do not delete original input files.

Expected command:

```bash
./run_transcribe.sh
```

Expected folder behavior:

```text
input/
  waters.m4a
output/
  waters/
    chunks/
    transcript_parts/
    waters_full_transcript.txt
```

If the script fails, inspect the error, fix the script, and rerun until `output/<filename>/<filename>_full_transcript.txt` is produced.
