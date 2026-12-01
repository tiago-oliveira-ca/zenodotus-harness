#!/usr/bin/env bash
# save-results.sh — fold an evaluation batch into the stocktake results file.
#
# Usage: save-results.sh RESULTS_JSON <<< "$EVAL_JSON"
#   stdin: { "skills": {...}, "mode"?: "full"|"quick", "batch_progress"?: {...} }
#
# Behavior: evaluated_at is always stamped with the current UTC time; incoming
# .skills entries override same-named existing ones while untouched entries are
# kept; .mode / .batch_progress are updated only when present on stdin. The
# write is atomic (temp file + rename) so a crash never truncates the file.

set -euo pipefail

results_json="${1:-}"

if [[ -z "$results_json" ]]; then
  printf 'Error: RESULTS_JSON argument required\n' >&2
  printf 'Usage: save-results.sh RESULTS_JSON <<< "$EVAL_JSON"\n' >&2
  exit 1
fi

# Keep the batch in a file, never on argv: `--argjson` puts it on the command line, which fails
# with E2BIG on Linux once a batch passes 128 KB.
batch_file=$(mktemp "${TMPDIR:-/tmp}/stocktake-batch.XXXXXX")
tmp=$(mktemp "${results_json}.XXXXXX")
trap 'rm -f "$batch_file" "$tmp"' EXIT
cat > "$batch_file"
if ! jq -e . >/dev/null 2>&1 < "$batch_file"; then
  printf 'Error: stdin is not valid JSON\n' >&2
  exit 1
fi

stamp=$(date -u +%Y-%m-%dT%H:%M:%SZ)

if [[ ! -f "$results_json" ]]; then
  # First run: the batch itself becomes the results file.
  jq --arg at "$stamp" '. + {evaluated_at: $at}' "$batch_file" > "$tmp"
else
  jq --arg at "$stamp" --slurpfile batch "$batch_file" '
    ($batch[0]) as $b
    | .evaluated_at = $at
    | .skills = ((.skills // {}) + ($b.skills // {}))
    | if $b | has("mode")           then .mode = $b.mode                     else . end
    | if $b | has("batch_progress") then .batch_progress = $b.batch_progress else . end
  ' "$results_json" > "$tmp"
fi

# Same directory as the target, so the rename is atomic: a crash never leaves a truncated file.
mv "$tmp" "$results_json"
