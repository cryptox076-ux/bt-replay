#!/usr/bin/env bash
# Runs the composite action's checks. All inputs arrive as environment variables.
set -uo pipefail

status=0
mkdir -p "$BT_OUTPUT_DIR" || exit 2
# Remove stale results from an earlier invocation.
rm -f -- "$BT_OUTPUT_DIR/diff.json" "$BT_OUTPUT_DIR/fuzz.json" "$BT_OUTPUT_DIR/report.html"

finish() {
  local result=pass
  if [ "$status" -ne 0 ]; then result=fail; fi
  if [ -n "${GITHUB_OUTPUT:-}" ]; then echo "result=$result" >> "$GITHUB_OUTPUT"; fi
  if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
    {
      echo "### bt-replay: $result"
      echo
      echo "- Fixture: \`$(printf '%s' "$BT_FIXTURE" | tr -d '\r\n\`')\`"
      echo "- Diff, fuzz and report files: workflow artifacts / \`$BT_OUTPUT_DIR\`"
    } >> "$GITHUB_STEP_SUMMARY"
  fi
  exit "$status"
}
trap finish EXIT

for name in BT_FUZZ BT_REPORT; do
  value="${!name}"
  if [ "$value" != true ] && [ "$value" != false ]; then
    echo "$name must be true or false, got: $value" >&2
    status=2
    exit "$status"
  fi
done

bt() { python -c 'from bt_replay.cli import main; raise SystemExit(main())' "$@"; }

if ! bt verify "$BT_FIXTURE"; then
  status=1
  exit "$status"
fi

if ! bt diff --fixture "$BT_FIXTURE" --baseline "$BT_BASELINE" --candidate "$BT_CANDIDATE" \
  --max-l1 "$BT_MAX_L1" --max-uid-delta "$BT_MAX_UID_DELTA" \
  --min-spearman "$BT_MIN_SPEARMAN" --max-top-k-churn "$BT_MAX_TOP_K_CHURN" \
  --top-k "$BT_TOP_K" --json-out "$BT_OUTPUT_DIR/diff.json"; then
  status=1
fi

if [ "$BT_FUZZ" = true ]; then
  if [[ "$BT_CANDIDATE" == *.json && -f "$BT_CANDIDATE" ]]; then
    echo "fuzz=true requires candidate to be a module.path:function" >&2
    status=1
  elif ! bt fuzz --fixture "$BT_FIXTURE" --scoring "$BT_CANDIDATE" --json-out "$BT_OUTPUT_DIR/fuzz.json"; then
    status=1
  fi
fi

if [ "$BT_REPORT" = true ]; then
  if ! bt report --fixture "$BT_FIXTURE" --baseline "$BT_BASELINE" --candidate "$BT_CANDIDATE" \
    --max-l1 "$BT_MAX_L1" --max-uid-delta "$BT_MAX_UID_DELTA" \
    --min-spearman "$BT_MIN_SPEARMAN" --max-top-k-churn "$BT_MAX_TOP_K_CHURN" \
    --top-k "$BT_TOP_K" -o "$BT_OUTPUT_DIR/report.html"; then
    status=1
  fi
fi
