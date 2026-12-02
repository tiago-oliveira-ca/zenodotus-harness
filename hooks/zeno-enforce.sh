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
# Heredoc bodies: text for a plain `cat`/`tee`, `git commit|tag` or `gh pr|issue|release` text command
# is data, unless the delimiter is unquoted and expands `$(…)`, or the same command mentions the file
# it writes in a way that could run it. A `python` body is checked by its quoted literals. Everything
# else, and any heredoc after syntax the scanner does not model, is inspected as commands.
#
# Failure policy: the secrets check fails CLOSED — if Python is missing, the payload cannot be
# parsed, or the command cannot be tokenised, a command that mentions a secret file is denied.
# Every other check fails open, so a bug here never blocks ordinary work. Not a sandbox: it does not
# see inside `eval`, scripts the model writes and runs, or variables that build a path. A heredoc file
# run only by a tool that does not name it (`npm test`, `pytest`) counts as such a script.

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
import secrets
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
HEREDOC = re.compile(r"""<<(-?)[ \t]*(?:'([^'\n]+)'|"([^"\n]+)"|(\\?)([A-Za-z0-9_.-]+))""")
TAG = secrets.token_hex(8)  # unguessable, so command text cannot collide with a marker
MARK = re.compile(TAG + r"_(\d+)_")
MAX_HEREDOCS = 40
# Syntax whose quoting this scanner does not model: with any of it before a heredoc, lift nothing.
UNMODELLED = re.compile(r"\$\{|\$\[|`|\$'|\bcase\b|[<>]\(")
PYTHON = re.compile(r"python(?:\d+(?:\.\d+)?)?")
RUNS_COMMANDS = re.compile(r"system|popen|subprocess|spawn|exec|pty|commands", re.IGNORECASE)
GH_TEXT = {"create", "edit", "comment", "close", "review"}
INERT = {"chmod", "ls", "rm", "stat", "wc", "head", "tail", "grep", "test", "[", "echo", "printf",
         "diff", "cmp", "touch", "mkdir"}
RUN_BY_TOOLS = {"makefile", "gnumakefile", "justfile", "package.json", "conftest.py", "setup.py",
                "pyproject.toml", "dockerfile", "rakefile", "build.rs", ".envrc"}
DOCS = []  # (body, expands) of every heredoc lifted out of the command
JUDGED = set()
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


def lift_heredocs(command):
    """Move heredoc bodies into DOCS, leave a marker word each, and drop comments.

    Quote-aware. An unterminated heredoc returns the command unchanged, so its text is inspected as
    commands.
    """
    command = command.replace("\r", "")
    out, stack, pending, first, i = [], ["cmd"], [], len(DOCS), 0
    while i < len(command):
        char, context, step = command[i], stack[-1], 1
        rest = command[i:i + 3]
        if char == "\\":
            step = 2
        elif context == "arith":
            if rest.startswith("))"):
                stack.pop()
                step = 2
        elif rest == "$((":
            stack.append("arith")
            step = 3
        elif rest.startswith("$("):
            stack.append("cmd")
            step = 2
        elif char == '"':
            stack.pop() if context == "dq" else stack.append("dq")
        elif context == "dq":
            pass
        elif char == "'":
            end = command.find("'", i + 1)
            step = (end if end != -1 else len(command)) - i + 1
        elif rest.startswith("(("):
            stack.append("arith")
            step = 2
        elif char == "(":
            stack.append("cmd")
        elif char == ")" and len(stack) > 1:
            stack.pop()
        elif (
            char == "#" and (i == 0 or command[i - 1] in " \t\n;|&(")
            and not re.search(r"`|\$\{", command[command.rfind("\n", 0, i) + 1:i])
        ):
            end = command.find("\n", i)
            i = end if end != -1 else len(command)
            continue
        elif rest == "<<<":
            step = 3
        elif rest.startswith("<<") and (match := HEREDOC.match(command, i)):
            if UNMODELLED.search(command, 0, i) or len(DOCS) + len(pending) >= MAX_HEREDOCS:
                del DOCS[first:]
                return command
            dash, single, double, escaped, bare = match.groups()
            pending.append((dash, single or double or bare, not (single or double or escaped)))
            out.append(f" {TAG}_{len(DOCS) + len(pending) - 1}_ ")
            i = match.end()
            continue
        elif char == "\n" and pending:
            i += 1
            for dash, word, expands in pending:
                lines = []
                while True:
                    if i >= len(command):
                        del DOCS[first:]
                        return command
                    end = command.find("\n", i)
                    end = end if end != -1 else len(command)
                    line = command[i:end].lstrip("\t") if dash else command[i:end]
                    i = end + 1
                    if line == word:
                        break
                    lines.append(line)
                DOCS.append(("\n".join(lines), expands))
            pending = []
            out.append("\n")
            continue
        out.append(command[i:i + step])
        i += step
    if pending:
        del DOCS[first:]
        return command
    return "".join(out)


def segments(command):
    """Yield (words, piped): piped is True when the segment reads the previous one's output."""
    command = command.replace("\r", "").replace("\n", ";")
    lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|()<>")
    lexer.whitespace_split = True
    lexer.commenters = ""  # newlines are ";" here, so a comment would swallow later commands
    current, piped = [], False
    tokens = []
    for token in lexer:
        glued = re.fullmatch(r"([;&|()]+)([<>].*)", token)  # `;<` is a separator, then a redirect
        tokens += glued.groups() if glued and not token.startswith("&>") else (token,)
    for token in tokens:
        if token in SEPARATORS or set(token) <= set(";&|()"):
            if current:
                yield current, piped
                piped = False
            current = []
            piped = piped or (token.startswith("|") and not token.startswith("||"))
        else:
            current.append(token)
    if current:
        yield current, piped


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


def inspect_substitutions(text, depth, full=None):
    """Inspect $(…) and `…` bodies; return (ask reason, text with them removed, markers kept)."""
    asked = None
    if depth < 4:
        while True:
            bodies = SUBSTITUTION.findall(text)
            if not bodies:
                break
            for dollar, backtick in bodies:
                asked = inspect(dollar or backtick, depth + 1, full) or asked
            # The command around a substitution consumes its output: `bash -c "$(cat <<EOF …)"`.
            text = SUBSTITUTION.sub(
                lambda m: " " + " ".join(x.group(0) for x in MARK.finditer(m.group(0))) + " ", text
            )
    return asked, text


def deny_secret():
    raise Deny(
        "this command references a protected credential file. Ask the user "
        "to supply the value another way"
    )


def check_literals(code):
    if any(protected_path(path) for path in INLINE_LITERAL.findall(code)):
        deny_secret()


def is_text_command(words):
    """True for commands known to treat a heredoc body purely as text."""
    head, args = words[0].rsplit("/", 1)[-1], words[1:]
    if head in {"cat", "tee"}:
        return True
    if head == "git":
        return args[:1] in (["commit"], ["tag"])
    return head == "gh" and args[:1] in (["pr"], ["issue"], ["release"]) and args[1:2] and args[1] in GH_TEXT


def written_files(words):
    files = [
        b for a, b in zip(words, words[1:])
        if ">" in a and set(a) <= set("<>&|") and not re.fullmatch(r"\d+|-", b)
    ]
    if words[0].rsplit("/", 1)[-1] == "tee":
        files += [w for w in words[1:] if not w.startswith(("-", ">", "<")) and not MARK.search(w)]
    return [f for f in files if f not in {"/dev/null", "/dev/stdout", "/dev/stderr"}]


def base(path):
    return path.rstrip("/").rsplit("/", 1)[-1].lower()


def may_be_run(files, marker, full):
    """True when the rest of the command could run a file this heredoc writes."""
    for path in files:
        name = base(path)
        if "$" in name or name in RUN_BY_TOOLS or re.search(r"(^|/)(hooks|\.husky|bin)/", path):
            return True
    names = {base(path) for path in files}
    # Another heredoc naming the file may run it; a brace expansion may spell its name.
    number = int(MARK.search(marker).group(1))
    for other, (body, _) in enumerate(DOCS):
        if other != number and any(n in body.lower() for n in names):
            return True
    if re.search(r"\{[^{}\s]*(,|\.\.)[^{}\s]*\}", full):
        return True
    computed = re.search(r"\$\(|`", full)  # a substitution can hide the runner or the name
    parsed = list(segments(full))
    for index, (words, piped) in enumerate(parsed):
        if any(marker in word for word in words):
            continue
        targets = written_files(words)
        hits = [
            word for word in words
            if any(re.search(r"(?<![\w.-])" + re.escape(n) + r"(?![\w.-])", word.lower()) for n in names)
            or (re.search(r"[*?\[]", word) and any(fnmatch.fnmatch(n, base(word)) for n in names))
        ]
        if len(hits) <= len([t for t in targets if base(t) in names]):
            continue
        in_pipeline = piped or (index + 1 < len(parsed) and parsed[index + 1][1])
        head = words[0].rsplit("/", 1)[-1]
        inert = head in INERT or (head == "git" and words[1:2] in (["add"], ["status"], ["diff"], ["commit"]))
        if in_pipeline or computed or not inert:
            return True
    return False


def judge_heredoc(number, consumer, full, depth):
    """Apply the rule for one heredoc and one command that receives it; return an ask reason."""
    JUDGED.add(number)
    body, expands = DOCS[number]
    asked = None
    if expands:
        asked, _ = inspect_substitutions(body, depth)
    words = strip_wrappers(list(consumer))
    plain = words == list(consumer)  # no sudo/env/xargs/assignment in front
    if any(word.rsplit("/", 1)[-1] == "xargs" for word in consumer):
        if any(protected_path(word) for word in body.split()):
            deny_secret()
    head = words[0].rsplit("/", 1)[-1] if words else ""
    if PYTHON.fullmatch(head):
        check_literals(body)
        if "-c" in words or RUNS_COMMANDS.search(body):
            for literal in INLINE_LITERAL.findall(body):
                asked = inspect(literal, depth + 1) or asked
            if "-c" in words:
                asked = inspect(body, depth + 1) or asked
    elif plain and words and is_text_command(words) and not re.search(r"[<>]\(|`", full):
        # Any redirect in the command counts: `{ cat <<E …; } > a.sh` writes the body too.
        files = [f for other, _ in segments(full) for f in written_files(other)]
        # Nested (`bash -c "cat > a.sh <<E …"`): the outer command is not in view, so assume it runs.
        if files and (depth > 0 or may_be_run(files, f"{TAG}_{number}_", full)):
            check_literals(body)
            asked = inspect(body, depth + 1) or asked
    else:  # a shell, another interpreter, or anything not known to treat the body as text
        check_literals(body) if head in {"node", "ruby", "perl", "php"} else None
        asked = inspect(body, depth + 1) or asked
    return asked


def inspect(command, depth=0, full=None):
    """Return an ask reason or None; raise Deny for a hard block."""
    if full is None:
        command = full = lift_heredocs(command)
    asked, command = inspect_substitutions(command, depth, full)
    parsed = list(segments(command))
    for index, (raw_words, _) in enumerate(parsed):
        for number in {int(m.group(1)) for w in raw_words for m in MARK.finditer(w)}:
            end = index + 1
            while end < len(parsed) and parsed[end][1]:
                end += 1  # the rest of the pipeline receives it too
            for consumer, _ in parsed[index:end]:
                asked = judge_heredoc(number, consumer, full, depth) or asked
        words = strip_wrappers(list(raw_words))
        if not words:
            continue
        head = words[0].rsplit("/", 1)[-1]
        flag = next((w for w in words[1:] if SHELL_C_FLAG.fullmatch(w)), None)
        if head in SHELLS and flag and depth < 3:
            inner = words[words.index(flag) + 1:]
            if inner:
                asked = inspect(MARK.sub(" ", inner[0]), depth + 1) or asked
                words = [words[0], *inner[1:]]
        if secret_in(words):
            deny_secret()
        asked = ask_reason(words) or asked
    if depth == 0:
        for number in range(len(DOCS)):  # never claimed by a command: treat as commands
            if number not in JUDGED:
                JUDGED.add(number)
                asked = inspect(DOCS[number][0], 1) or asked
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
