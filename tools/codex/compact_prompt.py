#!/usr/bin/env python3
"""Add the zeno compaction prompt to Codex's config.toml, unless the user set one.

    compact_prompt.py <config.toml> <backup-stamp>

Writes one marked block holding a top-level `compact_prompt` at the start of the file and changes
nothing else. Inline on purpose: Codex refuses to load its config when
`experimental_compact_prompt_file` names a missing or empty file. A config that already sets either
key, or that cannot be parsed, is left alone. To use another prompt, replace the whole block (a second
`compact_prompt` beside it is invalid TOML); a deleted block comes back on the next install, and an
edited one is left alone.
"""

import hashlib
import os
import re
import shutil
import sys
import tempfile
import tomllib
from pathlib import Path

PROMPT = Path(__file__).with_name("compact-prompt.md")
BEGIN = "# >>> zenodotus compact prompt"
END = "# <<< zenodotus compact prompt"
NOTE = "# Managed by install-codex.sh. To use your own, replace this whole block with your compact_prompt."
BLOCK = re.compile(
    rf"\A{re.escape(BEGIN)}\r?\n.*?^{re.escape(END)}\r?\n", re.DOTALL | re.MULTILINE
)
KEYS = ("compact_prompt", "experimental_compact_prompt_file")


def write(path, text, existed):
    """Replace path atomically, keeping its mode; path is already resolved through symlinks."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".zeno-tmp-")
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(text.encode("utf-8"))
        if existed:
            shutil.copymode(path, tmp)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def unedited(block):
    """True when a managed block still holds exactly the prompt it recorded."""
    found = re.search(r"^# sha256: ([0-9a-f]{64})\r?$", block, re.MULTILINE)
    data = tomllib.loads(block)
    prompt = data.get("compact_prompt")
    return (
        found is not None
        and list(data) == ["compact_prompt"]
        and isinstance(prompt, str)
        and hashlib.sha256(prompt.encode()).hexdigest() == found.group(1)
    )


def back_up(path, config, stamp):
    """Copy path beside config under a name that does not exist yet."""
    for n in range(100):
        name = f"{config.name}.bak-{stamp}" + (f"-{n}" if n else "")
        try:
            # Private from the start: the config may hold tokens.
            fd = os.open(
                config.with_name(name), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600
            )
        except FileExistsError:
            continue
        with os.fdopen(fd, "wb") as out:
            out.write(path.read_bytes())
        shutil.copymode(path, config.with_name(name))
        return
    raise OSError("no free backup name")


def update(config, stamp):
    """Return the line to print."""
    path = Path(os.path.realpath(config))
    existed = path.exists()
    text = path.read_bytes().decode("utf-8") if existed else ""
    tomllib.loads(text)
    if existed and not os.access(path, os.W_OK):
        return f"  · {config.name} is read-only; left alone"

    block = BLOCK.match(text)
    rest = text[block.end() :] if block else text
    if BEGIN in rest or END in rest:
        return f"  · {config.name} has an incomplete zenodotus block; left alone"
    if block and not unedited(block.group(0)):
        return f"  · the zenodotus block in {config.name} was edited; left alone"

    user = tomllib.loads(rest)
    if any(key in user for key in KEYS):
        new, message = rest, "  ✓ your own compaction prompt kept"
    else:
        prompt = PROMPT.read_text(encoding="utf-8").strip()
        digest = hashlib.sha256(prompt.encode()).hexdigest()
        new = (
            f"{BEGIN}\n{NOTE}\n# sha256: {digest}\n"
            f"compact_prompt = '''\n{prompt}'''\n{END}\n{rest}"
        )
        message = "  ✓ compaction prompt set (used only by providers without remote compaction)"
        check = tomllib.loads(new)
        # repr, because nan is never equal to itself
        if check.pop("compact_prompt") != prompt or repr(check) != repr(user):
            return f"  · {config.name} would change unexpectedly; left alone"
    if new != text:
        if existed:
            back_up(path, config, stamp)
        write(path, new, existed)
    return message


def main():
    config, stamp = Path(sys.argv[1]), sys.argv[2]
    try:
        print(update(config, stamp))
    except (OSError, ValueError, RecursionError) as error:
        # An extra must never stop the install.
        print(f"  · {config.name} not updated ({type(error).__name__}); left alone")


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    main()
