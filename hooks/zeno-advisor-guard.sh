#!/usr/bin/env bash
# Zeno Advisor guard — PreToolUse hook on Bash for the read-only (Advisor) agents.
#
# Wired from each Bash-holding Advisor's frontmatter (`hooks: PreToolUse: matcher: Bash`), so it
# runs only while that subagent is active. It blocks commands that change git state (HEAD, the
# index, the working tree, refs, remotes, config) or delete files, and allows everything else:
# test runs, linters, and read-only git (status, diff, log, show, branch listing, stash list).
# Background: a reviewer once switched the caller's tree to `main` and stashed in-flight work;
# a sentence in its Constraints did not stop it (agents/REGISTRY.md).
#
# Contract (Claude Code hooks): JSON on stdin {tool_name, tool_input: {command}}; exit 2 blocks
# the call and feeds stderr back to the agent; exit 0 allows it. Anything this script cannot
# parse is allowed — it only blocks what it recognises, and never wedges the agent on its own
# failure. Not a sandbox: it stops mistakes, not a determined adversary. It looks inside
# `bash -c` / `sh -c` strings, but not inside `eval`, backticks, or scripts the agent writes and runs;
# output redirection (`> file`, `tee`) is not inspected either.

PY=""
for _c in python3 python; do
  if command -v "$_c" >/dev/null 2>&1 && "$_c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' >/dev/null 2>&1; then PY="$_c"; break; fi
done
[ -z "$PY" ] && exit 0

SCRIPT="$(cat <<'PY'
import json, shlex, sys

ALWAYS = {
    "switch", "checkout", "reset", "clean", "commit", "push", "pull", "rebase", "merge",
    "cherry-pick", "revert", "restore", "am", "apply", "add", "rm", "mv", "gc", "prune",
    "update-ref", "update-index", "filter-branch", "filter-repo", "notes", "replace",
    "submodule", "checkout-index", "read-tree", "symbolic-ref",
}
GLOBAL_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path"}
BRANCH_MUTATING = {"-d", "-D", "-m", "-M", "-c", "-C", "-f", "--delete", "--move", "--copy",
                   "--force", "--set-upstream-to", "-u", "--unset-upstream", "--edit-description"}
BRANCH_VALUE_OPTS = {"--contains", "--no-contains", "--merged", "--no-merged", "--points-at",
                     "--sort", "--format"}
SEPARATORS = {";", "&&", "||", "|", "&", "(", ")", "\n"}
WRAPPERS = {"sudo", "command", "env", "time", "nice", "nohup", "xargs", "timeout", "exec", "builtin"}
WRAPPER_VALUE_OPTS = {"-u", "-g", "-U", "-C", "-h", "-p", "-n", "-s", "-k", "--signal", "--kill-after"}
SHELLS = {"bash", "sh", "zsh", "dash"}
FILE_DELETERS = {"rm", "mv", "truncate", "shred", "unlink", "rmdir"}


def segments(command):
    # shlex treats a newline as plain whitespace, so make it a command separator first.
    command = command.replace("\r", "").replace("\n", ";")
    lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|()")
    lexer.whitespace_split = True
    current = []
    for token in lexer:
        if token in SEPARATORS or set(token) <= set(";&|()"):
            if current:
                yield current
            current = []
        else:
            current.append(token)
    if current:
        yield current


def strip_wrappers(words):
    while words and (words[0] in WRAPPERS or "=" in words[0] and not words[0].startswith("-")):
        head = words.pop(0)
        if head in WRAPPERS:
            while words and words[0].startswith("-"):
                opt = words.pop(0)
                if opt in WRAPPER_VALUE_OPTS and words:
                    words.pop(0)
            if head == "timeout" and words:
                words.pop(0)  # the duration
    return words


def git_reason(args):
    i = 0
    while i < len(args) and args[i].startswith("-"):
        opt = args[i]
        i += 2 if opt in GLOBAL_WITH_VALUE else 1
    if i >= len(args):
        return None
    sub, rest = args[i], args[i + 1:]
    if sub in ALWAYS:
        return f"`git {sub}` changes repository state"
    if sub == "reflog" and rest and rest[0] in ("expire", "delete"):
        return f"`git reflog {rest[0]}` deletes reflog entries"
    if sub == "stash" and (not rest or rest[0] not in ("list", "show")):
        return "`git stash` changes the working tree"
    if sub == "branch":
        j = 0
        while j < len(rest):
            arg = rest[j]
            if arg in BRANCH_MUTATING:
                return f"`git branch {arg}` changes refs"
            if arg in BRANCH_VALUE_OPTS:
                j += 2
                continue
            if not arg.startswith("-") and "--list" not in rest and "-l" not in rest:
                return "`git branch <name>` creates a branch"
            j += 1
    if sub == "tag" and rest and not ({"-l", "--list", "-v", "--verify"} & set(rest)):
        return "`git tag` with arguments changes refs"
    if sub == "worktree" and rest and rest[0] != "list":
        return f"`git worktree {rest[0]}` changes worktrees"
    if sub == "remote" and rest and rest[0] not in ("-v", "--verbose", "show", "get-url"):
        return f"`git remote {rest[0]}` changes remotes"
    reads = {"--get", "--get-all", "--get-regexp", "--list", "-l"}
    positional = [a for a in rest if not a.startswith("-")]
    if sub == "config" and not (reads & set(rest)) and len(positional) != 1:
        return "`git config` with a value changes configuration"
    return None


def reason(command, depth=0):
    for words in segments(command):
        words = strip_wrappers(list(words))
        if not words:
            continue
        head = words[0].rsplit("/", 1)[-1]
        if head in SHELLS and "-c" in words and depth < 3:
            inner = words[words.index("-c") + 1:]
            if inner:
                found = reason(inner[0], depth + 1)
                if found:
                    return found
        if head in FILE_DELETERS:
            return f"`{head}` moves or deletes files"
        if head == "find" and ("-delete" in words or "-exec" in words and "rm" in words):
            return "`find -delete` deletes files"
        if head == "git":
            found = git_reason(words[1:])
            if found:
                return found
    return None


def main():
    try:
        payload = json.load(sys.stdin)
        if payload.get("tool_name") != "Bash":
            return 0
        command = (payload.get("tool_input") or {}).get("command") or ""
        why = reason(command)
    except Exception:
        return 0
    if not why:
        return 0
    print(
        f"Blocked by zeno-advisor-guard: {why}. This agent is read-only (Advisor tier): "
        "it may run tests, linters and read-only git (status, diff, log, show), but must not "
        "change the repository or delete files. Report the change you would make instead.",
        file=sys.stderr,
    )
    return 2


sys.exit(main())
PY
)"

"$PY" -c "$SCRIPT"
