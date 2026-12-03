#!/usr/bin/env python3
"""Build and query bounded, advisory code-impact graphs using the standard library."""

import argparse
import ast
import collections
import json
import os
import stat
import sys
from pathlib import Path

MAX_FILE = 1024 * 1024
MAX_GRAPH = 8 * 1024 * 1024
MAX_TOTAL_SOURCE = 16 * 1024 * 1024
MAX_IMPORT_NAMES = 100000
MAX_PATH_BYTES = 1024 * 1024
MAX_EDGES = 30000
MAX_FILES = 20000
EXCLUDED = {".git", ".venv", "node_modules", "__pycache__", "graphify-out"}
SAFE_TRAVERSAL = (
    os.open in os.supports_dir_fd
    and os.stat in os.supports_dir_fd
    and os.scandir in os.supports_fd
    and hasattr(os, "O_NOFOLLOW")
    and hasattr(os, "O_DIRECTORY")
)


def open_root(path):
    if not SAFE_TRAVERSAL:
        raise ValueError("safe source traversal unavailable on this platform")
    current = os.open(os.path.sep, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for component in Path(os.path.abspath(path)).parts[1:]:
            child = os.open(
                component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=current
            )
            os.close(current)
            current = child
        return current
    except BaseException:
        os.close(current)
        raise


def collect_sources(root):
    sources = {}
    entries = [0]
    total_bytes = [0]
    import_names = [0]
    path_bytes = [0]
    root_fd = open_root(root)

    def walk(fd, prefix, depth):
        if depth > 32:
            raise ValueError("directory depth exceeded")
        with os.scandir(fd) as iterator:
            for entry in iterator:
                entries[0] += 1
                if entries[0] > 100000:
                    raise ValueError("entry budget exceeded")
                name = entry.name
                rel = prefix + ("/" if prefix else "") + name
                info = os.stat(name, dir_fd=fd, follow_symlinks=False)
                if stat.S_ISLNK(info.st_mode):
                    raise ValueError("symlink encountered in source tree")
                if stat.S_ISDIR(info.st_mode) and name not in EXCLUDED:
                    child = os.open(
                        name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd
                    )
                    try:
                        walk(child, rel, depth + 1)
                    finally:
                        os.close(child)
                elif name.endswith(".py"):
                    if not stat.S_ISREG(info.st_mode) or len(sources) >= MAX_FILES:
                        raise ValueError("invalid source or file budget exceeded")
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
                            or info.st_size > MAX_FILE
                        ):
                            raise ValueError("unsafe or oversized source file")
                        with os.fdopen(child, "rb", closefd=False) as stream:
                            data = stream.read(MAX_FILE + 1)
                        if len(data) > MAX_FILE:
                            raise ValueError("oversized source file")
                        total_bytes[0] += len(data)
                        if total_bytes[0] > MAX_TOTAL_SOURCE:
                            raise ValueError("aggregate source budget exceeded")
                        tree = ast.parse(data, filename=rel)
                        imports = []
                        for item in ast.walk(tree):
                            if isinstance(item, (ast.Import, ast.ImportFrom)):
                                names = [alias.name for alias in item.names]
                                import_names[0] += len(names)
                                if import_names[0] > MAX_IMPORT_NAMES:
                                    raise ValueError("import budget exceeded")
                                imports.append(
                                    (
                                        isinstance(item, ast.ImportFrom),
                                        getattr(item, "level", 0),
                                        getattr(item, "module", None),
                                        names,
                                    )
                                )
                        path_bytes[0] += len(
                            json.dumps(rel, ensure_ascii=True).encode("utf-8")
                        )
                        if path_bytes[0] > MAX_PATH_BYTES:
                            raise ValueError("source path budget exceeded")
                        sources[rel] = imports
                        del tree
                    finally:
                        os.close(child)

    try:
        walk(root_fd, "", 0)
    finally:
        os.close(root_fd)
    if not sources:
        raise ValueError("no supported Python files found")
    return sources


def module_for(path):
    parts = path[:-3].split("/")
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def build(root, output):
    sources = collect_sources(root)
    modules = {}
    for path in sources:
        name = module_for(path)
        if name in modules:
            raise ValueError("ambiguous Python module names")
        modules[name] = path
    links = set()
    unresolved_imports = 0
    ambiguous_from_names = 0
    estimated_bytes = [
        1024
        + sum(
            3 * len(json.dumps(path, ensure_ascii=True).encode("utf-8")) + 256
            for path in sources
        )
    ]
    if estimated_bytes[0] > MAX_GRAPH:
        raise ValueError("graph node budget exceeded")

    def add_dependencies(importer, name):
        if len(name) > 2048 or name.count(".") > 63:
            raise ValueError("import name exceeds analysis budget")
        parts = name.split(".")
        for length in range(1, len(parts) + 1):
            candidate = ".".join(parts[:length])
            target = modules.get(candidate)
            if (
                target
                and target != importer
                and (length == len(parts) or target.endswith("/__init__.py"))
            ):
                edge = (importer, target)
                if edge not in links:
                    estimated_bytes[0] += (
                        len(json.dumps(importer, ensure_ascii=True).encode("utf-8"))
                        + len(json.dumps(target, ensure_ascii=True).encode("utf-8"))
                        + 256
                    )
                    if len(links) >= MAX_EDGES or estimated_bytes[0] > MAX_GRAPH:
                        raise ValueError("graph edge budget exceeded")
                    links.add(edge)

    for path, imports in sources.items():
        module = module_for(path)
        package = module if path.endswith("/__init__.py") else module.rpartition(".")[0]
        for is_from, level, module_name, names in imports:
            if not is_from:
                for name in names:
                    add_dependencies(path, name)
                    if name not in modules:
                        unresolved_imports += 1
                continue
            base = module_name or ""
            if level:
                parts = package.split(".") if package else []
                if level > len(parts):
                    unresolved_imports += len(names)
                    continue
                base = ".".join(
                    parts[: len(parts) - level + 1] + ([base] if base else [])
                )
            add_dependencies(path, base)
            for name in names:
                candidate = base + "." + name
                add_dependencies(path, candidate)
                if candidate not in modules:
                    if base in modules:
                        ambiguous_from_names += 1
                    else:
                        unresolved_imports += 1
    graph = {
        "format": "zeno-code-graph-v1",
        "directed": True,
        "advisory": True,
        "unresolved_imports": unresolved_imports,
        "ambiguous_from_names": ambiguous_from_names,
        "coverage": "Python static imports only; dynamic imports, other languages and external dependencies excluded",
        "nodes": [
            {"id": path, "label": path, "source_file": path} for path in sorted(sources)
        ],
        "links": [
            {"source": source, "target": target, "relation": "imports"}
            for source, target in sorted(links)
        ],
    }
    data = json.dumps(graph, indent=2, ensure_ascii=True).encode("utf-8") + b"\n"
    if len(data) > MAX_GRAPH:
        raise ValueError("graph exceeds size budget")
    fd = os.open(
        output,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
        0o600,
    )
    with os.fdopen(fd, "wb") as stream:
        stream.write(data)
    print(
        json.dumps(
            {
                "nodes": len(sources),
                "edges": len(links),
                "advisory": True,
                "unresolved_imports": unresolved_imports,
                "ambiguous_from_names": ambiguous_from_names,
            }
        )
    )


def impact(path, node, depth):
    if depth < 1 or depth > 20:
        raise ValueError("depth must be between 1 and 20")
    if not hasattr(os, "O_NOFOLLOW"):
        raise ValueError("safe graph reading unavailable on this platform")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0))
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_GRAPH:
            raise ValueError("graph is not a small regular file")
        with os.fdopen(fd, "rb", closefd=False) as stream:
            data = stream.read(MAX_GRAPH + 1)
    finally:
        os.close(fd)
    if len(data) > MAX_GRAPH:
        raise ValueError("graph exceeds size budget")
    # Accept only UTF-8 JSON: byte-level preflight must not be bypassed by UTF-16/32.
    decoded = data.decode("utf-8")
    if "\x00" in decoded:
        raise ValueError("graph contains invalid NUL bytes")
    # Bound decoder allocations before parsing while ignoring punctuation inside JSON strings.
    separators = containers = 0
    in_string = escaped = False
    for byte in data:
        if in_string:
            if escaped:
                escaped = False
            elif byte == 92:
                escaped = True
            elif byte == 34:
                in_string = False
        elif byte == 34:
            in_string = True
        elif byte == 44:
            separators += 1
        elif byte in (91, 123):
            containers += 1
        if separators > 500000 or containers > 200000:
            raise ValueError("graph structure budget exceeded")
    graph = json.loads(decoded)
    if (
        not isinstance(graph, dict)
        or not isinstance(graph.get("nodes"), list)
        or not isinstance(graph.get("links"), list)
    ):
        raise ValueError("unsupported graph structure")
    if len(graph["nodes"]) > 100000 or len(graph["links"]) > 500000:
        raise ValueError("graph exceeds element budget")
    labels = {}
    details = {}
    for item in graph["nodes"]:
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("id"), str)
            or item["id"] in labels
        ):
            raise ValueError("invalid or duplicate node")
        label = item.get("label", item["id"])
        if not isinstance(label, str):
            raise ValueError("invalid label")
        labels[item["id"]] = label
        details[item["id"]] = {
            "id": item["id"],
            "label": label,
            "source_file": item.get("source_file")
            if isinstance(item.get("source_file"), str)
            else None,
            "source_location": item.get("source_location")
            if isinstance(item.get("source_location"), str)
            else None,
        }
    matches = [key for key, label in labels.items() if node == key or node == label]
    if len(matches) != 1:
        raise ValueError("node missing or ambiguous; use a unique node ID")
    reverse = {key: [] for key in labels}
    directed = graph.get("directed", False)
    if not isinstance(directed, bool):
        raise ValueError("invalid directed flag")
    for item in graph["links"]:
        if (
            not isinstance(item, dict)
            or item.get("source") not in labels
            or item.get("target") not in labels
        ):
            raise ValueError("invalid edge")
        reverse[item["target"]].append(item["source"])
        if not directed:
            reverse[item["source"]].append(item["target"])
    start = matches[0]
    seen = {start}
    queue = collections.deque([(start, 0)])
    while queue:
        current, level = queue.popleft()
        if level >= depth:
            continue
        for parent in reverse[current]:
            if parent not in seen:
                seen.add(parent)
                queue.append((parent, level + 1))
    result = {
        "node": labels[start],
        "impacted": sorted(labels[key] for key in seen if key != start),
        "details": [details[key] for key in sorted(seen - {start})],
        "advisory": True,
        "directed": directed,
        "unresolved_imports": graph.get("unresolved_imports")
        if graph.get("format") == "zeno-code-graph-v1"
        else None,
        "ambiguous_from_names": graph.get("ambiguous_from_names")
        if graph.get("format") == "zeno-code-graph-v1"
        else None,
        "limitations": "Graph may be stale, incomplete, inferred, or undirected; verify call sites independently.",
    }
    print(json.dumps(result, indent=2, ensure_ascii=True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("build")
    create.add_argument("--root", required=True)
    create.add_argument("--out", required=True)
    query = commands.add_parser("impact")
    query.add_argument("--graph", required=True)
    query.add_argument("--node", required=True)
    query.add_argument("--depth", type=int, default=2)
    args = parser.parse_args()
    try:
        if args.command == "build":
            build(args.root, args.out)
        else:
            impact(args.graph, args.node, args.depth)
        return 0
    except (
        OSError,
        ValueError,
        TypeError,
        SyntaxError,
        UnicodeError,
        RecursionError,
    ) as error:
        print("code graph: " + str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
