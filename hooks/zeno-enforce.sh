#!/usr/bin/env bash
# Zeno enforce — session-wide PreToolUse hook on Bash (FEAT-runtime-enforcement).
#
# Turns three prompt rules into checks Claude Code runs before every shell command:
#   deny (exit 2)  — reading or sending a secret file (.env, .env.*, keys, credentials), and
#                    force-pushing to main/master;
#   ask            — push, merge, release, publish, deploy, and `rm` with both -r and -f: prints
#                    {"hookSpecificOutput": {"permissionDecision": "ask"}} so the user confirms;
#   allow          — everything else, silently.
# Template files (.env.example / .sample / .template) and metadata-only commands (ls, stat, test,
# git check-ignore) are allowed. Built-in tools (Read, Grep, Edit) are covered by the
# `permissions.deny` rules install.sh adds, not by this hook.
#
# Failure policy: the secrets check fails CLOSED — if Python is missing, the payload cannot be
# parsed, or the command cannot be tokenised, a command that mentions a secret file is denied.
# Every other check fails open, so a bug here never blocks ordinary work. Not a sandbox: it does not
# see inside `eval`, scripts the model writes and runs, or variables that build a path.

RAW=""
IFS= read -r -d '' RAW || true  # builtin: works with no PATH (the fail-closed path)

SECRET_ERE='(^|[^A-Za-z0-9_.-])(\.env(\.[A-Za-z0-9_.-]+)?|\.secrets|\.netrc|\.pgpass|\.npmrc|\.pypirc|id_(rsa|ed25519|ecdsa)[A-Za-z0-9_.-]*|[A-Za-z0-9_.-]+\.(pem|key)|credentials\.json|secrets\.json|\.aws/credentials|\.kube/config|\.docker/config\.json)($|[^A-Za-z0-9_./-])'

deny_raw() {
  # Fallback when Python cannot decide: deny if the raw payload names a secret file.
  local text="$RAW"
  shopt -s nocasematch
  while [[ "$text" =~ $SECRET_ERE ]]; do
    local name="${BASH_REMATCH[2]}"
    case "$name" in
      .env.example|.env.sample|.env.template|id_*.pub)
        text="${text#*"$name"}" ;;
      *)
        echo "Blocked by zeno-enforce: the command could not be parsed and names a secret file." >&2
        exit 2 ;;
    esac
  done
  exit 0
}

PY=""
for _c in python3 python; do
  if command -v "$_c" >/dev/null 2>&1 && "$_c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' >/dev/null 2>&1; then PY="$_c"; break; fi
done
[ -z "$PY" ] && deny_raw

# read -d '' rather than $(cat <<…): bash 3.2 miscounts the regex's parentheses inside $(…).
IFS= read -r -d '' SCRIPT <<'PY'
import fnmatch
import json
import re
import shlex
import sys

SECRET_NAMES = {
    ".env", ".secrets", ".netrc", ".pgpass", ".npmrc", ".pypirc", ".git-credentials",
    "credentials.json", "secrets.json",
}
SECRET_PATHS = {".aws/credentials", ".kube/config", ".docker/config.json"}
ENV_TEMPLATES = {".env.example", ".env.sample", ".env.template"}
PRIVATE_KEY = re.compile(r"id_(?:rsa|ed25519|ecdsa)[\w.-]*")
INLINE_LITERAL = re.compile(r"""['"]([^'"\n]+)['"]""")
SEARCH_TOOLS = {"grep", "egrep", "fgrep", "rg"}
SEARCH_TEXT_OPTIONS = {
    "-e", "--regexp", "-A", "-B", "-C", "--after-context", "--before-context",
    "--context", "--exclude", "--exclude-dir", "-t", "--type", "-T", "--type-not",
}
SEARCH_PATH_OPTIONS = {"-f", "--file", "-g", "--glob", "--iglob", "--include"}
SEPARATORS = {";", "&&", "||", "|", "&", "(", ")", "\n"}
WRAPPERS = {"sudo", "command", "env", "time", "nice", "nohup", "xargs", "timeout", "exec", "builtin"}
WRAPPER_VALUE_OPTS = {"-u", "-g", "-U", "-C", "-h", "-p", "-n", "-s", "-k", "--signal", "--kill-after"}
SHELLS = {"bash", "sh", "zsh", "dash"}
SHELL_C_FLAG = re.compile(r"-[A-Za-z]*c[A-Za-z]*")  # -c, -lc, -ec, -xc …
# $(…) (innermost first, also inside double quotes) and `…` bodies are commands of their own.
SUBSTITUTION = re.compile(r"\$\(([^()]*)\)|`([^`]*)`")
NON_READING = {"ls", "stat", "test", "[", "[[", "realpath", "basename", "dirname", "touch", "echo", "printf"}
GIT_METADATA = {"status", "check-ignore", "ls-files", "rev-parse", "check-ref-format"}
GIT_LOG_CONTENT = {"-p", "-u", "--patch", "-c", "--cc", "--combined-all-paths"}
TRUNK = {"main", "master"}
ASK = {
    ("gh", "pr", "merge"): "merging a pull request",
    ("gh", "release", "create"): "publishing a release",
    ("npm", "publish"): "publishing a package",
    ("pnpm", "publish"): "publishing a package",
    ("yarn", "publish"): "publishing a package",
    ("cargo", "publish"): "publishing a crate",
    ("twine", "upload"): "publishing a package",
    ("docker", "push"): "pushing an image",
    ("kubectl", "apply"): "changing a cluster",
    ("kubectl", "delete"): "changing a cluster",
    ("terraform", "apply"): "changing infrastructure",
    ("terraform", "destroy"): "destroying infrastructure",
    ("helm", "install"): "changing a cluster",
    ("helm", "upgrade"): "changing a cluster",
    ("helm", "uninstall"): "changing a cluster",
}


class Deny(Exception):
    pass


def segments(command):
    command = command.replace("\r", "").replace("\n", ";")
    lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|()<>")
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
                words.pop(0)
    return words


def git_sub(args):
    i = 0
    while i < len(args) and args[i].startswith("-"):
        i += 2 if args[i] in {"-C", "-c", "--git-dir", "--work-tree"} else 1
    return (args[i], args[i + 1:]) if i < len(args) else (None, [])


def protected_path(word):
    assignment = re.match(r"^(?:--)?[\w-]+=(.*)$", word)
    path = (assignment.group(1) if assignment else word).lstrip("@").split(";", 1)[0]
    if ":" in path and "://" not in path:
        # volume mounts (`a:b`), scp targets, refs (`HEAD:.env`): check every side
        return any(single_path(part) for part in path.split(":"))
    return single_path(path)


def single_path(path):
    parts = path.replace("\\", "/").lower().split("/")
    name = parts[-1]
    parent_and_name = "/".join(parts[-2:])
    if name in ENV_TEMPLATES:
        return False
    if name in SECRET_NAMES or parent_and_name in SECRET_PATHS:
        return True
    if name.startswith(".env.") or name.endswith((".pem", ".key")):
        return True
    if PRIVATE_KEY.fullmatch(name):
        return not name.endswith(".pub")
    if not any(character in name for character in "*?["):
        return False
    if parent_and_name.startswith(".ssh/") or parent_and_name in {
        ".aws/*", ".kube/*", ".docker/*",
    }:
        return True
    return name.startswith(".") and any(
        fnmatch.fnmatchcase(secret, name) for secret in SECRET_NAMES | {".env.local"}
    )


def search_paths(args):
    has_pattern = any(
        word in {"-f", "--file", "-e", "--regexp"}
        or word.startswith(("--file=", "--regexp=", "-e", "-f"))
        for word in args[:args.index("--") if "--" in args else len(args)]
    )
    options = True
    args = iter(args)
    for word in args:
        if options and word == "--":
            options = False
        elif options and word in SEARCH_TEXT_OPTIONS:
            next(args, None)
        elif options and word in SEARCH_PATH_OPTIONS:
            yield next(args, "")
        elif options and word.startswith(
            ("--file=", "-f", "--glob=", "--iglob=", "--include=", "-g")
        ):
            yield word.partition("=")[2] if word.startswith("--") else word[2:]
        elif options and word.startswith("-") and word != "-":
            continue
        elif not has_pattern:
            has_pattern = True
        else:
            yield word


def path_arguments(head, args):
    if head in NON_READING:
        return ()
    if head in SEARCH_TOOLS:
        return search_paths(args)
    if head == "git":
        sub, rest = git_sub(args)
        if sub in GIT_METADATA or (sub == "log" and not GIT_LOG_CONTENT.intersection(rest)):
            return ()
        if sub == "commit":
            rest = without_options(rest, {"-m", "--message"})
        return (word.partition(":")[2] or word for word in rest)
    if head == "gh" and args[:2] == ["pr", "create"]:
        return without_options(args[2:], {"--title", "--body", "-t", "-b"})
    return args


def without_options(args, options):
    args = iter(args)
    for word in args:
        option, separator, _ = word.partition("=")
        if option not in options:
            yield word
        elif not separator:
            next(args, None)


def secret_in(words):
    head = words[0].rsplit("/", 1)[-1]
    args = words[1:]
    for operator, target in zip(args, args[1:]):
        if operator in {"<", ">", ">>", "<>", ">|"} and protected_path(target):
            return target
    for argument in path_arguments(head, args):
        if protected_path(argument):
            return argument
    inline_flag = "-c" if re.fullmatch(r"python(?:\d+(?:\.\d+)?)?", head) else "-e"
    if head in {"node", "perl", "ruby", "php"} or inline_flag == "-c":
        if inline_flag in args:
            index = args.index(inline_flag) + 1
            if index < len(args):
                return next(
                    (path for path in INLINE_LITERAL.findall(args[index]) if protected_path(path)),
                    None,
                )
    return None


def force_push_to_trunk(rest):
    args = list(without_options(
        rest, {"--repo", "--receive-pack", "--exec", "-o", "--push-option"}
    ))
    force = any(
        arg in {"--force", "--mirror"} or arg.startswith("--force-with-lease")
        or (arg.startswith("-") and not arg.startswith("--") and "f" in arg[1:])
        for arg in args
    )
    positionals = [word for word in args if not word.startswith("-")]
    repo_option = any(word == "--repo" or word.startswith("--repo=") for word in rest)
    targets = positionals if repo_option else positionals[1:]
    if force and (not targets or {"--all", "--branches", "--mirror"}.intersection(rest)):
        return True
    for target in targets:
        plus = target.startswith("+")
        dest = target.lstrip("+").split(":")[-1].replace("refs/heads/", "")
        # A colon-less `feat/x` pushes to the same-named remote branch: clear, and not trunk.
        unclear = dest in {"", "HEAD"} or "*" in dest
        if (dest in TRUNK or unclear) and (force or plus):
            return True
    return False


def ask_reason(words):
    head = words[0].rsplit("/", 1)[-1]
    if head == "git":
        sub, rest = git_sub(words[1:])
        if sub == "push":
            if force_push_to_trunk(rest):
                raise Deny("force-pushing to main/master rewrites shared history")
            return "pushing to a remote"
        return None
    if head == "rm":
        flags = "".join(w[1:] for w in words[1:] if w.startswith("-") and not w.startswith("--"))
        longs = {w for w in words[1:] if w.startswith("--")}
        recursive = "r" in flags or "R" in flags or "--recursive" in longs
        force = "f" in flags or "--force" in longs
        return "recursively force-deleting files" if recursive and force else None
    if head == "terraform" and len(words) > 1 and words[1].startswith("-chdir="):
        words = [words[0], *words[2:]]
    for key, why in ASK.items():
        if tuple(w.rsplit("/", 1)[-1] if i == 0 else w for i, w in enumerate(words[: len(key)])) == key:
            return why
    return None


def inspect(command, depth=0):
    """Return an ask reason or None; raise Deny for a hard block."""
    asked = None
    if depth < 4:
        remaining = command
        while True:
            bodies = SUBSTITUTION.findall(remaining)
            if not bodies:
                break
            for dollar, backtick in bodies:
                asked = inspect(dollar or backtick, depth + 1) or asked
            remaining = SUBSTITUTION.sub(" ", remaining)  # peel one level, then look again
    for words in segments(command):
        words = strip_wrappers(list(words))
        if not words:
            continue
        head = words[0].rsplit("/", 1)[-1]
        flag = next((w for w in words[1:] if SHELL_C_FLAG.fullmatch(w)), None)
        if head in SHELLS and flag and depth < 3:
            inner = words[words.index(flag) + 1:]
            if inner:
                asked = inspect(inner[0], depth + 1) or asked
                words = [words[0], *inner[1:]]
        found = secret_in(words)
        if found:
            raise Deny(
                "this command references a protected credential file. Ask the user "
                "to supply the value another way"
            )
        asked = ask_reason(words) or asked
    return asked


def main():
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw)
        if payload.get("tool_name") != "Bash":
            return 0
        command = (payload.get("tool_input") or {}).get("command") or ""
    except Exception:
        return 3  # let the shell's raw fallback decide (fails closed for secrets)
    try:
        asked = inspect(command)
    except Deny as why:
        print(f"Blocked by zeno-enforce: {why}.")
        return 2
    except Exception:
        return 3
    if asked:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "ask",
            "permissionDecisionReason": f"zeno-enforce: {asked} needs your confirmation.",
        }}))
    return 0


sys.exit(main())
PY

OUT="$(printf '%s' "$RAW" | "$PY" -c "$SCRIPT" 2>/dev/null)"
CODE=$?
case "$CODE" in
  0) [ -n "$OUT" ] && printf '%s\n' "$OUT"; exit 0 ;;
  2) printf '%s\n' "$OUT" >&2; exit 2 ;;
  3) [ -z "$RAW" ] && exit 0; deny_raw ;;
  *) deny_raw ;;
esac
