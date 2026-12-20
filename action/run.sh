#!/usr/bin/env bash
# Runs undiff for the GitHub Action. Inputs arrive as environment variables, never pasted into code.
set -u

args=()
if [ -n "${UNDIFF_TEST:-}" ]; then
  args+=(--test "$UNDIFF_TEST")
fi
if [ "${UNDIFF_STRICT:-false}" = "true" ]; then
  args+=(--strict)
fi

compare=()
if [ -n "${UNDIFF_BASE:-}" ]; then
  base=$(git merge-base "$UNDIFF_BASE" HEAD 2>/dev/null) || {
    message="Can't find $UNDIFF_BASE in this checkout. Use actions/checkout with fetch-depth: 0."
    if [ "${UNDIFF_STRICT:-false}" = "true" ]; then
      echo "::error title=Undiff::$message"
      exit 2
    fi
    echo "::warning title=Undiff::$message"
    exit 0
  }
  compare=("$(git rev-parse --short "$base")..HEAD")
fi

extra=()
if [ -n "${UNDIFF_ARGS:-}" ]; then
  read -r -a extra <<< "$UNDIFF_ARGS"
fi

"$UNDIFF_PY" -m undiff ${compare[@]+"${compare[@]}"} ${args[@]+"${args[@]}"} --markdown undiff-summary.md --html undiff-report.html ${extra[@]+"${extra[@]}"}
code=$?

if [ -f undiff-summary.md ] && [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
  cat undiff-summary.md >> "$GITHUB_STEP_SUMMARY"
fi
rm -f undiff-summary.md

if [ "${UNDIFF_STRICT:-false}" = "true" ]; then
  exit "$code"
fi
case "$code" in
  0|1) exit 0 ;;
  2) echo "::warning title=Undiff::Undiff could not judge this change. See the step log for why."; exit 0 ;;
  3) echo "::warning title=Undiff::The tests behaved inconsistently, so Undiff's results are unreliable."; exit 0 ;;
  *) exit "$code" ;;
esac
