#!/bin/zsh
set -euo pipefail

cd "$(dirname "$0")/.."

MODE="${MODE:-balanced}"
LANGUAGE="${LANGUAGE:-Chinese}"
INPUT_FILE="${INPUT_FILE:-}"
FORCE="${FORCE:-0}"
FASTER_WHISPER_DOWNLOAD="${FASTER_WHISPER_DOWNLOAD:-0}"
AUTO_FALLBACK="${AUTO_FALLBACK:-1}"
COMPUTE_TYPE="${COMPUTE_TYPE:-int8}"
CPU_THREADS="${CPU_THREADS:-0}"
NUM_WORKERS="${NUM_WORKERS:-1}"

usage() {
  cat <<'USAGE'
Usage:
  INPUT_FILE=meeting.m4a MODE=balanced scripts/run_named_meeting.sh
  INPUT_FILE=meeting.m4a MODE=max_accuracy scripts/run_named_meeting.sh
  INPUT_FILE=meeting.m4a MODE=cleanup_only scripts/run_named_meeting.sh

Options:
  INPUT_FILE   Required. File name in input/ or an absolute file path.
  MODE         balanced, max_accuracy, or cleanup_only. Default: balanced.
  LANGUAGE     Default: Chinese. Use English for English source audio.
  FORCE        Default: 0. Set FORCE=1 to regenerate existing ASR outputs.

Supported input formats:
  .mp3 .m4a .mp4 .wav .aac .mov .flac .ogg
USAGE
}

fail() {
  echo "ERROR: $*" >&2
  exit 1
}

format_duration() {
  local seconds="$1"
  awk -v s="$seconds" 'BEGIN {
    if (s == "" || s <= 0) {
      print "unknown"
      exit
    }
    total = int(s + 0.5)
    h = int(total / 3600)
    m = int((total % 3600) / 60)
    sec = total % 60
    printf "%02d:%02d:%02d (%.1f seconds)", h, m, sec, s
  }'
}

if [[ -z "$INPUT_FILE" ]]; then
  usage >&2
  fail "INPUT_FILE is required so the workflow does not sweep every file in input/."
fi

case "$MODE" in
  balanced|max_accuracy|cleanup_only)
    ;;
  *)
    usage >&2
    fail "MODE must be one of: balanced, max_accuracy, cleanup_only."
    ;;
esac

if [[ "$INPUT_FILE" = /* ]]; then
  source_path="$INPUT_FILE"
else
  source_path="input/$INPUT_FILE"
fi

if [[ ! -f "$source_path" ]]; then
  fail "Input file not found: $source_path"
fi

source_name="${source_path:t}"
ext="${source_name:e:l}"

case "$ext" in
  mp3|m4a|mp4|wav|aac|mov|flac|ogg)
    ;;
  *)
    fail "Unsupported input extension .$ext. Expected one of: .mp3 .m4a .mp4 .wav .aac .mov .flac .ogg"
    ;;
esac

ffprobe_bin=""
if command -v ffprobe >/dev/null 2>&1; then
  ffprobe_bin="$(command -v ffprobe)"
elif [[ -x /opt/homebrew/bin/ffprobe ]]; then
  ffprobe_bin="/opt/homebrew/bin/ffprobe"
fi

if [[ -n "$ffprobe_bin" ]]; then
  duration="$("$ffprobe_bin" -v error -show_entries format=duration -of default=noprint_wrappers=1:nokey=1 "$source_path" 2>/dev/null || true)"
  echo "Input duration: $(format_duration "$duration")"
else
  echo "Input duration: unknown (ffprobe not found)"
fi

echo "Input file: $source_path"
echo "Mode: $MODE"
echo "Language: $LANGUAGE"

case "$MODE" in
  balanced)
    exec env \
      INPUT_FILE="$INPUT_FILE" \
      LANGUAGE="$LANGUAGE" \
      MOST_ACCURATE=1 \
      ASR_ENGINE=faster-whisper \
      MODEL=large-v3-turbo \
      FORCE="$FORCE" \
      FASTER_WHISPER_DOWNLOAD="$FASTER_WHISPER_DOWNLOAD" \
      AUTO_FALLBACK="$AUTO_FALLBACK" \
      COMPUTE_TYPE="$COMPUTE_TYPE" \
      CPU_THREADS="$CPU_THREADS" \
      NUM_WORKERS="$NUM_WORKERS" \
      ./run_transcribe.sh
    ;;
  max_accuracy)
    exec env \
      INPUT_FILE="$INPUT_FILE" \
      LANGUAGE="$LANGUAGE" \
      MOST_ACCURATE=1 \
      ASR_ENGINE=stable-ts \
      MODEL=large-v3 \
      FORCE="$FORCE" \
      ./run_transcribe.sh
    ;;
  cleanup_only)
    exec env \
      INPUT_FILE="$INPUT_FILE" \
      LANGUAGE="$LANGUAGE" \
      CLEANUP_ONLY=1 \
      MOST_ACCURATE=1 \
      ./run_transcribe.sh
    ;;
esac
