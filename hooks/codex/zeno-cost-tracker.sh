#!/usr/bin/env bash
# Zeno Stop hook (Codex CLI) — appends one cumulative cost/token snapshot per session to
# $CODEX_HOME/metrics/costs.jsonl, in the same row schema /cost-report reads
# (timestamp, session_id, transcript_path, model, input_tokens, output_tokens,
# cache_write_tokens, cache_read_tokens, estimated_cost_usd).
#
# Contract confirmed live on codex-cli 0.171.0 (STORY-codex-hooks-port), not assumed:
# - Stop stdin: {session_id, turn_id, transcript_path, cwd, hook_event_name, model,
#   permission_mode, stop_hook_active, last_assistant_message}. Stop fires only on a completed
#   turn — an errored or quota-limited turn never reaches it.
# - The rollout at transcript_path holds `event_msg` records whose payload.type is
#   "token_count"; payload.info.total_token_usage is the thread's cumulative usage
#   {input_tokens, cached_input_tokens, cache_write_input_tokens, output_tokens,
#   reasoning_output_tokens, total_tokens}. input_tokens INCLUDES cached_input_tokens, and
#   output_tokens includes reasoning. So the last snapshot is the session total — no summing.
#
# Written next to the installed hook ($CODEX_HOME/hooks/.. -> $CODEX_HOME), so a sandboxed
# CODEX_HOME never writes into the real ~/.codex.
#
# Never blocks the stop and never crashes the session: any failure exits 0 with no output.

PY=""
for _c in python3 python; do
  if command -v "$_c" >/dev/null 2>&1 && "$_c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' >/dev/null 2>&1; then PY="$_c"; break; fi
done
[ -z "$PY" ] && exit 0

CODEX_ROOT="$(cd "$(dirname "$0")/.." 2>/dev/null && pwd)" || exit 0
# Git Bash hands native Windows Python a POSIX path (/c/Users/...) it cannot resolve.
if command -v cygpath >/dev/null 2>&1; then CODEX_ROOT="$(cygpath -m "$CODEX_ROOT")"; fi

# The script goes in as `-c` so the hook's stdin reaches Python untouched. Passing the payload
# through an env var instead fails with E2BIG on Linux once `last_assistant_message` exceeds the
# 128 KB single-string limit, which would silently drop that session's row.
SCRIPT="$(cat <<'PY'
import datetime, json, os, re, sys

# USD per million tokens: (input, cached_input, output), effective-dated, ascending.
# Only models with a sourced rate appear here; anything else is logged with
# estimated_cost_usd = null rather than priced at a guessed rate. Codex on a ChatGPT plan is
# subscription-billed, so these figures are the API-equivalent cost, not an invoice.
# gpt-6.2-sol: $2 / $0.10 / $10 Standard tier, as published by third-party pricing aggregators
# in Nov 2026 (not yet cross-checked against openai.com/api/pricing). Prompts above 272K input
# tokens bill at a higher tier that a cumulative total cannot detect; this underestimates them.
PRICING = {
    "gpt-6.2-sol": [("2026-11-01", 2.0, 0.10, 10.0)],
}

def rate_for(model, iso_date):
    # Exact id, or the same id with a dated snapshot suffix. A longer variant such as
    # "gpt-6.2-sol-mini" is a different model and stays unpriced.
    tiers = PRICING.get(re.sub(r"-\d{4}-\d{2}-\d{2}$", "", model))
    if tiers is None:
        return None
    applicable = [t for t in tiers if t[0] <= iso_date]
    return (applicable[-1] if applicable else tiers[0])[1:]

def last_total_usage(path):
    last = None
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if '"token_count"' not in line:
                continue
            try:
                obj = json.loads(line)
            except Exception:
                continue
            payload = obj.get("payload")
            if obj.get("type") != "event_msg" or not isinstance(payload, dict):
                continue
            info = payload.get("info")
            if payload.get("type") == "token_count" and isinstance(info, dict):
                total = info.get("total_token_usage")
                if isinstance(total, dict):
                    last = total
    return last

def main():
    try:
        payload = json.load(sys.stdin)
    except Exception:
        return
    if not isinstance(payload, dict):
        return
    transcript_path = payload.get("transcript_path")
    if not transcript_path or not os.path.isfile(transcript_path):
        return
    try:
        usage = last_total_usage(transcript_path)
    except Exception:
        return
    if usage is None:
        return

    def n(key):
        return int(usage.get(key) or 0)

    cached = n("cached_input_tokens")
    uncached = max(n("input_tokens") - cached, 0)
    output = n("output_tokens")
    model = payload.get("model") or "unknown"
    now = datetime.datetime.now(datetime.timezone.utc)

    rates = rate_for(model, now.strftime("%Y-%m-%d"))
    # cache_write_input_tokens is logged but not priced separately: it is assumed to sit inside
    # input_tokens and bill at the input rate. Observed as 0 on every run so far; unconfirmed.
    cost = None
    if rates is not None:
        in_rate, cached_rate, out_rate = rates
        cost = round((uncached * in_rate + cached * cached_rate + output * out_rate) / 1_000_000, 6)

    row = {
        "timestamp": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "session_id": payload.get("session_id") or "unknown",
        "transcript_path": transcript_path,
        "model": model,
        "input_tokens": uncached,
        "output_tokens": output,
        "cache_write_tokens": n("cache_write_input_tokens"),
        "cache_read_tokens": cached,
        "estimated_cost_usd": cost,
    }
    try:
        metrics_dir = os.path.join(os.environ["CODEX_ROOT"], "metrics")
        os.makedirs(metrics_dir, exist_ok=True)
        with open(os.path.join(metrics_dir, "costs.jsonl"), "a", encoding="utf-8") as out:
            out.write(json.dumps(row) + "\n")
    except Exception:
        return

main()
PY
)"

CODEX_ROOT="$CODEX_ROOT" "$PY" -c "$SCRIPT" 2>/dev/null

exit 0
