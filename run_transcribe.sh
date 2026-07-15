#!/bin/zsh
set -euo pipefail

cd "$(dirname "$0")"

CLEANUP_WAS_SET="${+CLEANUP}"
TARGETED_RETRY_WAS_SET="${+TARGETED_RETRY}"

MODEL="${MODEL:-}"
LANGUAGE="${LANGUAGE:-}"
ACCURACY="${ACCURACY:-}"
TASK="${TASK:-transcribe}"
SEGMENT_SECONDS="${SEGMENT_SECONDS:-600}"
FORCE="${FORCE:-0}"
INPUT_FILE="${INPUT_FILE:-}"
CLEANUP="${CLEANUP:-0}"
CLEANUP_ONLY="${CLEANUP_ONLY:-0}"
CHATGPT_HANDOFF="${CHATGPT_HANDOFF:-1}"
TIMESTAMPED_REVIEW="${TIMESTAMPED_REVIEW:-1}"
TARGETED_RETRY="${TARGETED_RETRY:-0}"
MAX_TARGETED_RETRY_SECONDS="${MAX_TARGETED_RETRY_SECONDS:-300}"
TARGETED_RETRY_MODEL="${TARGETED_RETRY_MODEL:-large-v3}"
TARGETED_RETRY_CONTEXT_BEFORE_SECONDS="${TARGETED_RETRY_CONTEXT_BEFORE_SECONDS:-8}"
TARGETED_RETRY_CONTEXT_AFTER_SECONDS="${TARGETED_RETRY_CONTEXT_AFTER_SECONDS:-4}"
MOST_ACCURATE="${MOST_ACCURATE:-0}"
ASR_ENGINE="${ASR_ENGINE:-}"
STYLE_REFERENCE="${STYLE_REFERENCE:-}"
VAD_THRESHOLD="${VAD_THRESHOLD:-0.35}"
COMPUTE_TYPE="${COMPUTE_TYPE:-int8}"
CPU_THREADS="${CPU_THREADS:-0}"
NUM_WORKERS="${NUM_WORKERS:-1}"
MODEL_LOAD_TIMEOUT_SECONDS="${MODEL_LOAD_TIMEOUT_SECONDS:-600}"
FASTER_WHISPER_DOWNLOAD="${FASTER_WHISPER_DOWNLOAD:-0}"
AUTO_FALLBACK="${AUTO_FALLBACK:-1}"
FALLBACK_MODEL="${FALLBACK_MODEL:-large-v3}"
NO_SPEECH_THRESHOLD="${NO_SPEECH_THRESHOLD:-0.2}"
LOGPROB_THRESHOLD="${LOGPROB_THRESHOLD:--2.0}"
COMPRESSION_RATIO_THRESHOLD="${COMPRESSION_RATIO_THRESHOLD:-2.8}"
CONDITION_ON_PREVIOUS_TEXT="${CONDITION_ON_PREVIOUS_TEXT:-false}"
INITIAL_PROMPT="${INITIAL_PROMPT:-}"
FALLBACK_LANGUAGE="${FALLBACK_LANGUAGE:-Chinese}"
COVERAGE_CHECK="${COVERAGE_CHECK:-true}"
MIN_CHARS_PER_SPEECH_MINUTE="${MIN_CHARS_PER_SPEECH_MINUTE:-120}"
MIN_NON_SILENT_SECONDS_FOR_CHECK="${MIN_NON_SILENT_SECONDS_FOR_CHECK:-45}"
RETRY_SEGMENT_SECONDS="${RETRY_SEGMENT_SECONDS:-120}"
BEAM_SIZE="${BEAM_SIZE:-5}"
BEST_OF="${BEST_OF:-5}"
PATIENCE="${PATIENCE:-1.0}"

export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"

is_truthy() {
  case "${1:l}" in
    1|true|yes|y) return 0 ;;
    *) return 1 ;;
  esac
}

if is_truthy "$CLEANUP_ONLY"; then
  CLEANUP="1"
fi

if is_truthy "$MOST_ACCURATE"; then
  MODEL="${MODEL:-large-v3-turbo}"
  ASR_ENGINE="${ASR_ENGINE:-faster-whisper}"
  ACCURACY="${ACCURACY:-recommended-faster-whisper}"
  if [ "$TARGETED_RETRY_WAS_SET" = "0" ]; then
    TARGETED_RETRY="1"
  fi
  if [ "$CLEANUP_WAS_SET" = "0" ]; then
    CLEANUP="1"
  fi
fi

prompt_language() {
  if [ -n "$LANGUAGE" ] || [ ! -t 0 ]; then
    LANGUAGE="${LANGUAGE:-auto}"
    return
  fi

  echo "Select transcript language:"
  echo "  1) Auto-detect (recommended)"
  echo "  2) English"
  echo "  3) Chinese"
  echo "  4) Custom Whisper language name"
  printf "Choice [1]: "
  read LANGUAGE_CHOICE

  case "${LANGUAGE_CHOICE:-1}" in
    1) LANGUAGE="auto" ;;
    2) LANGUAGE="English" ;;
    3) LANGUAGE="Chinese" ;;
    4)
      printf "Enter language, for example English, Chinese, Japanese: "
      read LANGUAGE
      LANGUAGE="${LANGUAGE:-auto}"
      ;;
    *)
      echo "ERROR: Invalid language choice: $LANGUAGE_CHOICE"
      exit 1
      ;;
  esac
}

prompt_accuracy() {
  if [ -n "$MODEL" ]; then
    ACCURACY="${ACCURACY:-custom/env}"
    return
  fi

  if [ -n "$ACCURACY" ]; then
    case "${ACCURACY:l}" in
      fast)
        if [ "${LANGUAGE:l}" = "english" ]; then
          MODEL="base.en"
        else
          MODEL="base"
        fi
        ;;
      balanced) MODEL="medium" ;;
      recommended|turbo) MODEL="turbo" ;;
      maximum|max|large|large-v3) MODEL="large-v3" ;;
      *)
        echo "ERROR: Invalid ACCURACY value: $ACCURACY"
        echo "Use one of: fast, balanced, recommended, maximum"
        exit 1
        ;;
    esac
    return
  fi

  if [ ! -t 0 ]; then
    MODEL="${MODEL:-turbo}"
    ACCURACY="recommended"
    return
  fi

  echo ""
  echo "Select accuracy/speed:"
  echo "  1) Fast draft: base.en for English, base otherwise"
  echo "  2) Balanced: medium"
  echo "  3) Recommended quality: turbo"
  echo "  4) Maximum accuracy: large-v3"
  echo "  5) Custom Whisper model"
  printf "Choice [3]: "
  read ACCURACY_CHOICE

  case "${ACCURACY_CHOICE:-3}" in
    1)
      if [ "${LANGUAGE:l}" = "english" ]; then
        MODEL="base.en"
      else
        MODEL="base"
      fi
      ACCURACY="fast"
      ;;
    2) MODEL="medium"; ACCURACY="balanced" ;;
    3) MODEL="turbo"; ACCURACY="recommended" ;;
    4) MODEL="large-v3"; ACCURACY="maximum" ;;
    5)
      printf "Enter Whisper model, for example small, medium, turbo, large-v3: "
      read MODEL
      MODEL="${MODEL:-turbo}"
      ACCURACY="custom"
      ;;
    *)
      echo "ERROR: Invalid accuracy choice: $ACCURACY_CHOICE"
      exit 1
      ;;
  esac
}

prompt_force() {
  if is_truthy "$FORCE" || [ ! -t 0 ]; then
    return
  fi

  if find output -path "*/transcript_parts/*.txt" -print -quit 2>/dev/null | grep -q .; then
    echo ""
    printf "Existing chunk transcripts found. Regenerate them? [y/N]: "
    read FORCE_CHOICE
    if is_truthy "${FORCE_CHOICE:-no}"; then
      FORCE="1"
    fi
  fi
}

if is_truthy "$CLEANUP_ONLY"; then
  LANGUAGE="${LANGUAGE:-auto}"
  MODEL="${MODEL:-cleanup-only}"
  ACCURACY="cleanup-only"
else
  prompt_language
  prompt_accuracy
  prompt_force
fi

echo "=== Local Whisper Transcription Workflow ==="
echo "Project folder: $(pwd)"
echo "Model: $MODEL"
echo "Accuracy: ${ACCURACY:-custom/env}"
echo "Task: $TASK"
echo "Language: ${LANGUAGE:-auto/none}"
echo "Segment seconds: $SEGMENT_SECONDS"
echo "Force regenerate transcripts: $FORCE"
echo "Input file: ${INPUT_FILE:-all supported files in input/}"
echo "Web cleanup package: $CLEANUP"
echo "Cleanup only: $CLEANUP_ONLY"
echo "ChatGPT/Codex handoff: $CHATGPT_HANDOFF"
echo "Timestamped review: $TIMESTAMPED_REVIEW"
echo "Targeted retry review: $TARGETED_RETRY"
echo "Targeted retry model: $TARGETED_RETRY_MODEL"
echo "Max targeted retry seconds: $MAX_TARGETED_RETRY_SECONDS"
echo "Targeted retry context before seconds: $TARGETED_RETRY_CONTEXT_BEFORE_SECONDS"
echo "Targeted retry context after seconds: $TARGETED_RETRY_CONTEXT_AFTER_SECONDS"
echo "Most accurate mode: $MOST_ACCURATE"
echo "ASR engine: ${ASR_ENGINE:-openai-whisper}"
echo "Style reference: ${STYLE_REFERENCE:-none}"
echo "No speech threshold: $NO_SPEECH_THRESHOLD"
echo "Logprob threshold: $LOGPROB_THRESHOLD"
echo "Compression ratio threshold: $COMPRESSION_RATIO_THRESHOLD"
echo "Condition on previous text: $CONDITION_ON_PREVIOUS_TEXT"
echo "Coverage check: $COVERAGE_CHECK"
echo "Fallback language: ${FALLBACK_LANGUAGE:-none}"
echo "Retry segment seconds: $RETRY_SEGMENT_SECONDS"
echo "Beam size: $BEAM_SIZE"
echo "Best of: $BEST_OF"
echo "Patience: $PATIENCE"
echo "VAD threshold: $VAD_THRESHOLD"
echo "Compute type: $COMPUTE_TYPE"
echo "CPU threads: $CPU_THREADS"
echo "Num workers: $NUM_WORKERS"
echo "Model load timeout seconds: $MODEL_LOAD_TIMEOUT_SECONDS"
echo "Faster-whisper download allowed: $FASTER_WHISPER_DOWNLOAD"
echo "Automatic fallback: $AUTO_FALLBACK"
echo "Fallback model: $FALLBACK_MODEL"
echo ""

if [ -x "/opt/homebrew/bin/ffmpeg" ]; then
  FFMPEG="/opt/homebrew/bin/ffmpeg"
elif command -v ffmpeg >/dev/null 2>&1; then
  FFMPEG="$(command -v ffmpeg)"
else
  echo "ERROR: ffmpeg not found."
  echo "Install it with: brew install ffmpeg"
  exit 1
fi

echo "Using ffmpeg: $FFMPEG"

if [ -x "/opt/homebrew/bin/python3" ]; then
  PYTHON="/opt/homebrew/bin/python3"
elif command -v python3 >/dev/null 2>&1; then
  PYTHON="$(command -v python3)"
else
  echo "ERROR: python3 not found."
  echo "Install Homebrew Python with: brew install python"
  exit 1
fi

echo "Using Python: $PYTHON"

if [ ! -d ".venv" ]; then
  echo "Creating clean local virtual environment..."
  "$PYTHON" -m venv .venv
fi

source .venv/bin/activate

echo "Using venv Python: $(which python)"

mkdir -p input output

EXTRA_ARGS=()
if is_truthy "$FORCE"; then
  EXTRA_ARGS+=(--force)
fi
if [ -n "$INPUT_FILE" ]; then
  EXTRA_ARGS+=(--input-file "$INPUT_FILE")
fi

make_timestamped_review() {
  if ! is_truthy "$TIMESTAMPED_REVIEW" || [ -z "$INPUT_FILE" ]; then
    return
  fi

  local source_path="$INPUT_FILE"
  local source_name="${source_path:t}"
  local stem="${source_name:r}"
  stem="${stem//[^[:alnum:]_.-]/_}"
  stem="${stem##[._-]}"
  local job_dir="output/$stem"
  local stable_json="$job_dir/${stem}_stable_ts_${MODEL//-/_}_result.json"
  if [ ! -f "$stable_json" ]; then
    stable_json="$job_dir/${stem}_stable_ts_${FALLBACK_MODEL//-/_}_result.json"
  fi
  if [ ! -f "$stable_json" ]; then
    local matches=("$job_dir"/${stem}_stable_ts_*_result.json(N))
    if [ ${#matches[@]} -gt 0 ]; then
      stable_json="${matches[1]}"
    fi
  fi
  if [ -f "$stable_json" ]; then
    python scripts/format_transcript_segments.py \
      --input-json "$stable_json" \
      --output "$job_dir/${stem}_timestamped_review_transcript.md" \
      --source-name "$source_name"
  fi
}

make_quality_audit() {
  if [ -z "$INPUT_FILE" ]; then
    return
  fi

  local source_path="$INPUT_FILE"
  if [[ "$source_path" != /* ]]; then
    source_path="input/$source_path"
  fi
  local source_name="${source_path:t}"
  local stem="${source_name:r}"
  stem="${stem//[^[:alnum:]_.-]/_}"
  stem="${stem##[._-]}"
  local job_dir="output/$stem"
  local stable_json="$job_dir/${stem}_stable_ts_${MODEL//-/_}_result.json"
  if [ ! -f "$stable_json" ]; then
    stable_json="$job_dir/${stem}_stable_ts_${FALLBACK_MODEL//-/_}_result.json"
  fi
  if [ ! -f "$stable_json" ]; then
    local matches=("$job_dir"/${stem}_stable_ts_*_result.json(N))
    if [ ${#matches[@]} -gt 0 ]; then
      stable_json="${matches[1]}"
    fi
  fi
  local transcript="$job_dir/${stem}_most_accurate_raw_transcript.txt"
  if [ ! -f "$stable_json" ] || [ ! -f "$transcript" ]; then
    return
  fi

  python scripts/audit_transcript_quality.py \
    --source-audio "$source_path" \
    --segments-json "$stable_json" \
    --transcript "$transcript" \
    --output "$job_dir/${stem}_quality_audit.md" \
    --ffmpeg "$FFMPEG"
}

make_targeted_retry_review() {
  if ! is_truthy "$TARGETED_RETRY" || [ -z "$INPUT_FILE" ]; then
    return
  fi

  local source_path="$INPUT_FILE"
  if [[ "$source_path" != /* ]]; then
    source_path="input/$source_path"
  fi
  local source_name="${source_path:t}"
  local stem="${source_name:r}"
  stem="${stem//[^[:alnum:]_.-]/_}"
  stem="${stem##[._-]}"
  local job_dir="output/$stem"
  local stable_json="$job_dir/${stem}_stable_ts_${MODEL//-/_}_result.json"
  if [ ! -f "$stable_json" ]; then
    stable_json="$job_dir/${stem}_stable_ts_${FALLBACK_MODEL//-/_}_result.json"
  fi
  if [ ! -f "$stable_json" ]; then
    local matches=("$job_dir"/${stem}_stable_ts_*_result.json(N))
    if [ ${#matches[@]} -gt 0 ]; then
      stable_json="${matches[1]}"
    fi
  fi
  if [ ! -f "$stable_json" ]; then
    echo "Skipping targeted retry: stable-ts JSON not found for $source_name"
    return
  fi

  local retry_args=(
    python scripts/retry_low_confidence_segments.py
    --source-audio "$source_path" \
    --segments-json "$stable_json" \
    --output-dir output \
    --model "$TARGETED_RETRY_MODEL" \
    --task "$TASK" \
    --language "$LANGUAGE" \
    --initial-prompt "$INITIAL_PROMPT" \
    --ffmpeg "$FFMPEG" \
    --max-total-seconds "$MAX_TARGETED_RETRY_SECONDS" \
    --context-before-seconds "$TARGETED_RETRY_CONTEXT_BEFORE_SECONDS" \
    --context-after-seconds "$TARGETED_RETRY_CONTEXT_AFTER_SECONDS" \
    --beam-size "$BEAM_SIZE" \
    --best-of "$BEST_OF" \
    --patience "$PATIENCE" \
    --vad-threshold "$VAD_THRESHOLD"
  )
  if is_truthy "$FORCE"; then
    retry_args+=(--force)
  fi

  "${retry_args[@]}"
}

if ! is_truthy "$CLEANUP_ONLY" && [ "${ASR_ENGINE:l}" != "faster-whisper" ]; then
  if python -c "import whisper" >/dev/null 2>&1; then
    echo "Whisper already installed inside .venv."
  else
    echo "Installing Whisper inside .venv..."
    python -m pip install --upgrade pip >/dev/null
    python -m pip install -U openai-whisper >/dev/null
  fi

  if ! WHISPER_MODEL="$MODEL" python -c 'import os, sys, whisper; sys.exit(0 if os.environ["WHISPER_MODEL"] in whisper.available_models() else 1)' >/dev/null 2>&1; then
    echo "Whisper model '$MODEL' is not available in the installed package."
    echo "Updating openai-whisper inside .venv..."
    python -m pip install -U openai-whisper >/dev/null
  fi

  if ! WHISPER_MODEL="$MODEL" python -c 'import os, sys, whisper; sys.exit(0 if os.environ["WHISPER_MODEL"] in whisper.available_models() else 1)' >/dev/null 2>&1; then
    echo "ERROR: Whisper model '$MODEL' is still not available after update."
    echo "Try a different model such as medium, large-v3, or small."
    exit 1
  fi

fi

if ! is_truthy "$CLEANUP_ONLY"; then
  if [ "${ASR_ENGINE:l}" = "faster-whisper" ]; then
    if python -c "import faster_whisper" >/dev/null 2>&1; then
      echo "faster-whisper already installed inside .venv."
    else
      echo "Installing faster-whisper inside .venv..."
      python -m pip install -U faster-whisper >/dev/null
    fi

    if ! FW_MODEL="$MODEL" python -c 'import os, sys; from faster_whisper.utils import available_models; model=os.environ["FW_MODEL"]; sys.exit(0 if model in available_models() or "/" in model else 1)' >/dev/null 2>&1; then
      echo "ERROR: faster-whisper model '$MODEL' is not recognized."
      echo "Use large-v3-turbo for recommended speed/quality or large-v3 for maximum accuracy."
      exit 1
    fi

    FW_EXTRA_ARGS=()
    if ! is_truthy "$FASTER_WHISPER_DOWNLOAD"; then
      FW_EXTRA_ARGS+=(--local-files-only)
    fi

    FW_CMD=(
      python scripts/transcribe_faster_whisper.py
      --input-dir input \
      --output-dir output \
      --model "$MODEL" \
      --task "$TASK" \
      --language "$LANGUAGE" \
      --initial-prompt "$INITIAL_PROMPT" \
      --ffmpeg "$FFMPEG" \
      --beam-size "$BEAM_SIZE" \
      --vad-threshold "$VAD_THRESHOLD" \
      --compute-type "$COMPUTE_TYPE" \
      --cpu-threads "$CPU_THREADS" \
      --num-workers "$NUM_WORKERS" \
      --model-load-timeout-seconds "$MODEL_LOAD_TIMEOUT_SECONDS" \
      "${FW_EXTRA_ARGS[@]}" \
      "${EXTRA_ARGS[@]}"
    )

    if ! "${FW_CMD[@]}"; then
      if is_truthy "$AUTO_FALLBACK"; then
        echo ""
        echo "faster-whisper path failed. Falling back to stable-ts with cached model: $FALLBACK_MODEL"
        if python -c "import stable_whisper" >/dev/null 2>&1; then
          echo "stable-ts already installed inside .venv."
        else
          echo "Installing stable-ts inside .venv..."
          python -m pip install -U stable-ts packaging >/dev/null
        fi

        python scripts/transcribe_stable_ts.py \
          --input-dir input \
          --output-dir output \
          --model "$FALLBACK_MODEL" \
          --task "$TASK" \
          --language "$LANGUAGE" \
          --initial-prompt "$INITIAL_PROMPT" \
          --ffmpeg "$FFMPEG" \
          --beam-size "$BEAM_SIZE" \
          --best-of "$BEST_OF" \
          --patience "$PATIENCE" \
          --vad-threshold "$VAD_THRESHOLD" \
          "${EXTRA_ARGS[@]}"
        make_quality_audit
        make_timestamped_review
        make_targeted_retry_review
      else
        exit 1
      fi
    fi
  elif [ "${ASR_ENGINE:l}" = "stable-ts" ] || is_truthy "$MOST_ACCURATE"; then
    if python -c "import stable_whisper" >/dev/null 2>&1; then
      echo "stable-ts already installed inside .venv."
    else
      echo "Installing stable-ts inside .venv..."
      python -m pip install -U stable-ts packaging >/dev/null
    fi

    python scripts/transcribe_stable_ts.py \
      --input-dir input \
      --output-dir output \
      --model "$MODEL" \
      --task "$TASK" \
      --language "$LANGUAGE" \
      --initial-prompt "$INITIAL_PROMPT" \
      --ffmpeg "$FFMPEG" \
      --beam-size "$BEAM_SIZE" \
      --best-of "$BEST_OF" \
      --patience "$PATIENCE" \
      --vad-threshold "$VAD_THRESHOLD" \
      "${EXTRA_ARGS[@]}"
    make_quality_audit
    make_timestamped_review
    make_targeted_retry_review
  else
    python scripts/transcribe_audio.py \
      --input-dir input \
      --output-dir output \
      --model "$MODEL" \
      --task "$TASK" \
      --language "$LANGUAGE" \
      --segment-seconds "$SEGMENT_SECONDS" \
      --ffmpeg "$FFMPEG" \
      --no-speech-threshold "$NO_SPEECH_THRESHOLD" \
      --logprob-threshold "$LOGPROB_THRESHOLD" \
      --compression-ratio-threshold "$COMPRESSION_RATIO_THRESHOLD" \
      --condition-on-previous-text "$CONDITION_ON_PREVIOUS_TEXT" \
      --initial-prompt "$INITIAL_PROMPT" \
      --fallback-language "$FALLBACK_LANGUAGE" \
      --coverage-check "$COVERAGE_CHECK" \
      --min-chars-per-speech-minute "$MIN_CHARS_PER_SPEECH_MINUTE" \
      --min-non-silent-seconds-for-check "$MIN_NON_SILENT_SECONDS_FOR_CHECK" \
      --retry-segment-seconds "$RETRY_SEGMENT_SECONDS" \
      --beam-size "$BEAM_SIZE" \
      --best-of "$BEST_OF" \
      --patience "$PATIENCE" \
      "${EXTRA_ARGS[@]}"
  fi
else
  echo "Skipping Whisper transcription; CLEANUP_ONLY=1."
fi

if is_truthy "$CLEANUP"; then
  echo ""
  echo "=== Web Cleanup Package / Computer Use Handoff ==="

  CLEANUP_ARGS=(
    --output-dir output
  )
  if [ -n "$INPUT_FILE" ]; then
    CLEANUP_ARGS+=(--input-file "$INPUT_FILE")
  fi
  if [ -n "$STYLE_REFERENCE" ]; then
    CLEANUP_ARGS+=(--style-reference "$STYLE_REFERENCE")
  fi
  if is_truthy "$MOST_ACCURATE"; then
    CLEANUP_ARGS+=(--raw-suffix "_most_accurate_raw_transcript.txt")
  fi

  python scripts/enhance_outputs.py "${CLEANUP_ARGS[@]}"
fi

if is_truthy "$CHATGPT_HANDOFF"; then
  echo ""
  echo "=== ChatGPT/Codex Handoff ==="

  HANDOFF_ARGS=(
    --output-dir output
  )
  if [ -n "$INPUT_FILE" ]; then
    HANDOFF_ARGS+=(--input-file "$INPUT_FILE")
  fi
  if is_truthy "$MOST_ACCURATE"; then
    HANDOFF_ARGS+=(--raw-suffix "_most_accurate_raw_transcript.txt")
  fi

  python scripts/create_chatgpt_handoff.py "${HANDOFF_ARGS[@]}"
fi

echo ""
echo "=== DONE ==="
echo "Check the output/ folder."
open output || true
