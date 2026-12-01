#!/usr/bin/env bash
# Regression test for hooks/codex/zeno-cost-tracker.sh against the Codex Stop-hook contract
# captured live on codex-cli 0.171.0 (STORY-codex-hooks-port): the Stop payload carries
# session_id / turn_id / transcript_path / model, and the rollout at transcript_path carries
# cumulative usage in event_msg/token_count records (info.total_token_usage), where
# input_tokens INCLUDES cached_input_tokens.

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
HOOK_SRC="$REPO_ROOT/hooks/codex/zeno-cost-tracker.sh"
TEST_ROOT="$(mktemp -d)"
trap 'rm -rf "$TEST_ROOT"' EXIT

# Install the hook the way install-codex.sh does: $CODEX_HOME/hooks/<script>.
HOME_DIR="$TEST_ROOT/codex"
mkdir -p "$HOME_DIR/hooks"
cp "$HOOK_SRC" "$HOME_DIR/hooks/zeno-cost-tracker.sh"
HOOK="$HOME_DIR/hooks/zeno-cost-tracker.sh"
OUT="$HOME_DIR/metrics/costs.jsonl"

ROLLOUT="$TEST_ROOT/rollout.jsonl"
usage() { # input cached write output
  printf '{"input_tokens":%s,"cached_input_tokens":%s,"cache_write_input_tokens":%s,"output_tokens":%s,"reasoning_output_tokens":0,"total_tokens":0}' "$1" "$2" "$3" "$4"
}
{
  echo '{"type":"session_meta","payload":{"session_id":"s1"}}'
  echo '{"type":"turn_context","payload":{"model":"gpt-6.2-sol"}}'
  echo "{\"type\":\"event_msg\",\"payload\":{\"type\":\"token_count\",\"info\":{\"total_token_usage\":$(usage 1000 400 0 10),\"last_token_usage\":$(usage 1000 400 0 10)}}}"
  echo 'not json'
  echo '{"type":"event_msg","payload":{"type":"token_count","info":null}}'
  echo "{\"type\":\"event_msg\",\"payload\":{\"type\":\"token_count\",\"info\":{\"total_token_usage\":$(usage 3000000 1000000 0 100000),\"last_token_usage\":$(usage 2000 600 0 90)}}}"
} > "$ROLLOUT"
# Codex on Windows hands the hook a native transcript path; mirror that under Git Bash.
native() { if command -v cygpath >/dev/null 2>&1; then cygpath -m "$1"; else printf '%s' "$1"; fi; }
ROLLOUT="$(native "$ROLLOUT")"

payload() { # model transcript
  printf '{"session_id":"s1","turn_id":"t1","transcript_path":"%s","cwd":"/x","hook_event_name":"Stop","model":"%s","permission_mode":"default","stop_hook_active":false,"last_assistant_message":"ok"}' "$2" "$1"
}

# 1. Priced model: last cumulative snapshot wins, cached split out of input. Silent on success.
test -z "$(payload gpt-6.2-sol "$ROLLOUT" | bash "$HOOK")"
# 2. Unpriced model: tokens logged, cost null (never a guessed rate).
test -z "$(payload gpt-unknown-model "$ROLLOUT" | bash "$HOOK")"
# 3. A dated snapshot of a priced model is priced; a different variant is not.
payload gpt-6.2-sol-2026-11-20 "$ROLLOUT" | bash "$HOOK"
payload gpt-6.2-sol-mini "$ROLLOUT" | bash "$HOOK"
# 4. A payload larger than Linux's 128 KB single-argument limit still logs a row.
BIG="$(head -c 200000 /dev/zero | tr '\0' 'a')"
printf '{"session_id":"s1","transcript_path":"%s","model":"gpt-6.2-sol","last_assistant_message":"%s"}' "$ROLLOUT" "$BIG" | bash "$HOOK"
# 5. Missing transcript, a rollout with no usage, garbage stdin: no row, no failure, no output.
test -z "$(payload gpt-6.2-sol "$TEST_ROOT/missing.jsonl" | bash "$HOOK")"
echo '{"type":"session_meta","payload":{}}' > "$TEST_ROOT/empty.jsonl"
test -z "$(payload gpt-6.2-sol "$TEST_ROOT/empty.jsonl" | bash "$HOOK")"
test -z "$(echo 'garbage' | bash "$HOOK")"
# 6. Unwritable metrics directory: exit 0, no output.
#    Skipped where chmod cannot make a directory read-only (Git Bash on Windows, root).
RO_HOME="$TEST_ROOT/ro"
mkdir -p "$RO_HOME/hooks" && cp "$HOOK" "$RO_HOME/hooks/" && chmod 555 "$RO_HOME"
if ( : > "$RO_HOME/probe" ) 2>/dev/null; then
  rm -f "$RO_HOME/probe"
  echo "skip: read-only directory case (chmod has no effect here)"
else
  test -z "$(payload gpt-6.2-sol "$ROLLOUT" | bash "$RO_HOME/hooks/zeno-cost-tracker.sh")"
  test ! -e "$RO_HOME/metrics"
fi
chmod 755 "$RO_HOME"

python3 - "$(native "$OUT")" <<'PY'
import json, sys
rows = [json.loads(l) for l in open(sys.argv[1])]
assert len(rows) == 5, rows
priced, unpriced, dated, variant, big = rows
assert dated["estimated_cost_usd"] == priced["estimated_cost_usd"], dated
assert variant["estimated_cost_usd"] is None, variant
assert big["estimated_cost_usd"] == priced["estimated_cost_usd"], big
assert priced["session_id"] == "s1" and priced["model"] == "gpt-6.2-sol"
assert priced["input_tokens"] == 2_000_000, priced      # 3,000,000 - 1,000,000 cached
assert priced["cache_read_tokens"] == 1_000_000, priced
assert priced["cache_write_tokens"] == 0, priced
assert priced["output_tokens"] == 100_000, priced
# 2.0 * 2 + 0.10 * 1 + 10.0 * 0.1 = 5.1
assert abs(priced["estimated_cost_usd"] - 5.1) < 1e-9, priced
assert unpriced["model"] == "gpt-unknown-model"
assert unpriced["estimated_cost_usd"] is None, unpriced
assert unpriced["input_tokens"] == 2_000_000
for key in ("timestamp", "session_id", "transcript_path", "model", "input_tokens",
            "output_tokens", "cache_write_tokens", "cache_read_tokens", "estimated_cost_usd"):
    assert key in priced, key
PY

echo "Codex cost-tracker hook test passed"
