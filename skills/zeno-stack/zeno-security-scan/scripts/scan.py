#!/usr/bin/env python3
"""Bounded, read-only harness inventory; findings are not a security verdict."""

import argparse
import hashlib
import json
import os
import re
import stat
from pathlib import Path

MAX_BYTES = 1024 * 1024
MAX_ENTRIES = 10000
MAX_FILES = 200
MAX_TOTAL_BYTES = 16 * 1024 * 1024
MAX_DEPTH = 32
MAX_FINDINGS = 2000
CONFIG_NAMES = {"settings.json", "settings.local.json", "mcp.json", ".mcp.json"}
TEXT_NAMES = {"CLAUDE.md", "AGENTS.md", "SKILL.md"}
EXCLUDED = {".git", "node_modules", ".venv", "__pycache__"}
SAFE_NAMES = (
    CONFIG_NAMES | TEXT_NAMES | {".claude", ".codex", "hooks", "agents", "skills"}
)
SECRET_NAME = re.compile(r"(?:api.?key|token|password|secret)", re.I)
TOKENS = re.compile(r"\b(?:curl|wget)\b|\|[ \t]*(?:ba|z|da)?sh\b", re.I)


DESCRIPTOR_TRAVERSAL = (
    os.open in os.supports_dir_fd
    and os.stat in os.supports_dir_fd
    and os.scandir in os.supports_fd
    and hasattr(os, "O_NOFOLLOW")
    and hasattr(os, "O_DIRECTORY")
)


def remote_shell(text):
    """Recognize a fetch followed by a shell pipe in one linear pass."""
    for line in text.splitlines():
        seen_fetch = False
        for match in TOKENS.finditer(line):
            if match.group().startswith("|"):
                if seen_fetch:
                    return True
            else:
                seen_fetch = True
    return False


def safe_name(name):
    """Render untrusted path components without exposing their contents."""
    if name in SAFE_NAMES:
        return name
    return "name-" + hashlib.sha256(os.fsencode(name)).hexdigest()[:16]


def selected(name, context):
    return (
        name in CONFIG_NAMES | TEXT_NAMES
        or ("hooks" in context and Path(name).suffix in {".sh", ".js", ".py"})
        or ("agents" in context and Path(name).suffix == ".md")
    )


def open_root(path):
    """Open every root component without following symbolic links."""
    if not DESCRIPTOR_TRAVERSAL:
        raise OSError("safe descriptor traversal unavailable")
    absolute = os.path.abspath(path)
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(os.path.sep, flags)
    try:
        for component in Path(absolute).parts[1:]:
            next_fd = os.open(component, flags, dir_fd=fd)
            os.close(fd)
            fd = next_fd
        return fd
    except BaseException:
        os.close(fd)
        raise


def scan(root):
    findings, errors, scanned, exclusions = [], [], [], []
    counts = {"entries": 0, "files": 0, "bytes": 0}

    def add(relative, rule, location):
        if len(findings) >= MAX_FINDINGS:
            raise ValueError("finding budget exceeded")
        findings.append({"path": relative, "rule": rule, "location": location})

    def visit(value, relative, location="$", secret_key=False, depth=0):
        if depth > MAX_DEPTH:
            raise ValueError("JSON depth exceeded")
        if isinstance(value, dict):
            for index, (name, child) in enumerate(value.items()):
                visit(
                    child,
                    relative,
                    location + ".field[" + str(index) + "]",
                    bool(SECRET_NAME.search(str(name))),
                    depth + 1,
                )
        elif isinstance(value, list):
            for i, child in enumerate(value):
                visit(
                    child,
                    relative,
                    location + "[" + str(i) + "]",
                    secret_key,
                    depth + 1,
                )
        elif isinstance(value, str):
            if (
                secret_key
                and value
                and not (value.startswith("$") or value.startswith("<"))
            ):
                add(relative, "literal-secret", location)
            if value.strip() in {"Bash(*)", "Bash", "Bash(**)"}:
                add(relative, "broad-shell", location)
            if remote_shell(value):
                add(relative, "remote-shell", location)

    def walk(fd, relative, context, depth):
        if depth > MAX_DEPTH:
            errors.append({"path": relative, "reason": "directory depth exceeded"})
            return
        try:
            names = os.scandir(fd)
        except OSError:
            errors.append({"path": relative, "reason": "directory unreadable"})
            return
        try:
            for entry in names:
                name = entry.name
                counts["entries"] += 1
                if counts["entries"] > MAX_ENTRIES:
                    errors.append({"path": relative, "reason": "entry budget exceeded"})
                    return
                safe = (relative + "/" if relative else "") + safe_name(name)
                try:
                    info = os.stat(name, dir_fd=fd, follow_symlinks=False)
                    if stat.S_ISLNK(info.st_mode):
                        errors.append({"path": safe, "reason": "symlink skipped"})
                    elif stat.S_ISDIR(info.st_mode):
                        if selected(name, context):
                            errors.append(
                                {"path": safe, "reason": "expected file is a directory"}
                            )
                            continue
                        if name in EXCLUDED:
                            exclusions.append(safe)
                            continue
                        child = os.open(
                            name,
                            os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                            dir_fd=fd,
                        )
                        try:
                            walk(child, safe, context | {name}, depth + 1)
                        finally:
                            os.close(child)
                    elif stat.S_ISREG(info.st_mode) and selected(name, context):
                        counts["files"] += 1
                        if counts["files"] > MAX_FILES:
                            raise ValueError("file budget exceeded")
                        child = os.open(
                            name,
                            os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0),
                            dir_fd=fd,
                        )
                        try:
                            info = os.fstat(child)
                            if (
                                not stat.S_ISREG(info.st_mode)
                                or info.st_nlink != 1
                                or info.st_size > MAX_BYTES
                            ):
                                raise ValueError("not a small regular file")
                            with os.fdopen(child, "rb", closefd=False) as stream:
                                data = stream.read(MAX_BYTES + 1)
                            if len(data) > MAX_BYTES:
                                raise ValueError("file too large")
                            counts["bytes"] += len(data)
                            if counts["bytes"] > MAX_TOTAL_BYTES:
                                raise ValueError("total byte budget exceeded")
                        finally:
                            os.close(child)
                        content = data.decode("utf-8")
                        if name in CONFIG_NAMES:
                            visit(json.loads(content), safe)
                        else:
                            for number, line in enumerate(content.splitlines(), 1):
                                if remote_shell(line):
                                    add(safe, "remote-shell", "line " + str(number))
                        scanned.append(safe)
                    elif selected(name, context):
                        errors.append({"path": safe, "reason": "not a regular file"})
                except (OSError, ValueError, UnicodeError, RecursionError):
                    errors.append(
                        {
                            "path": safe,
                            "reason": "unsafe, unreadable, invalid, or over budget",
                        }
                    )

        except OSError:
            errors.append({"path": relative, "reason": "directory iteration failed"})
        finally:
            names.close()

    try:
        root_fd = open_root(str(root))
    except OSError:
        errors.append(
            {
                "path": ".",
                "reason": "target unavailable, unsafe, or unsupported platform",
            }
        )
    else:
        try:
            walk(root_fd, "", {os.path.basename(os.path.abspath(str(root)))}, 0)
        finally:
            os.close(root_fd)
    if not scanned:
        errors.append({"path": ".", "reason": "no supported harness files scanned"})
    return {
        "complete": not errors,
        "files_scanned": scanned,
        "findings": findings,
        "errors": errors,
        "exclusions": sorted(set(exclusions)),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--path", required=True, help="harness directory to inspect")
    args = parser.parse_args()
    report = scan(Path(args.path))
    print(json.dumps(report, indent=2))
    return 0 if report["complete"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
