"""reaper.coderefs — scan a source tree for references to a flag.

Per CONTRACT.md "Flag identifiers in code", each flag has ONE canonical
identifier (the camelCase code name) used as a STRING LITERAL in both
languages — ``flags["<codeName>"]`` (TS) and ``flags.get("<codeName>")``
(Py) — plus the snake_case seeded name. This module counts occurrences
of either identifier form across a source tree so the classifier can tell
"unused" flags (zero refs) from the rest.

Pure and deterministic: no network, no I/O beyond reading the tree,
byte-stable results for a given tree (walk order is sorted).
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable, Mapping, Sequence, Union

__all__ = ["scan_flag_refs", "scan_flag_refs_by_file"]

#: Directory names that are NEVER scanned (default skip set).
DEFAULT_SKIP_DIRS: tuple[str, ...] = (
    "node_modules",
    "dist",
    "build",
    ".venv",
    "__pycache__",
)

PathLike = Union[str, Path]


def _roots_to_scan(tree: PathLike, extra_roots: Iterable[PathLike] = ()) -> list[Path]:
    roots = [Path(tree)]
    roots.extend(Path(r) for r in extra_roots)
    return roots


def _identifier_pattern(names: Sequence[str]) -> re.Pattern:
    """Word-boundary pattern matching any of the given identifier forms.

    ``newCheckoutFlow`` and ``new_checkout_flow`` are distinct identifiers,
    so each gets its own alternation; deduplicated so a code name identical
    to its seeded form is not counted twice.
    """
    unique = dict.fromkeys(n for n in names if n)  # order-preserving dedupe
    return re.compile("|".join(rf"\b{re.escape(name)}\b" for name in unique))


def _iter_source_files(root: Path, exclude_files: Iterable[str],
                       skip_dirs: Iterable[str]) -> list[Path]:
    """Deterministically list scannable files under ``root``.

    Skips whole directory trees named in ``skip_dirs`` (default:
    node_modules/dist/build/.venv/__pycache__) and files whose basename
    is in ``exclude_files`` (e.g. ``seed_flags.py``). Result is sorted so
    repeated runs are stable.
    """
    if not root.is_dir():
        return []
    skip_dir_set = set(skip_dirs)
    exclude_set = set(exclude_files)
    files: list[Path] = []
    for dirpath, dirnames, filenames in _sorted_walk(root, skip_dir_set):
        for fname in filenames:
            if fname in exclude_set:
                continue
            files.append(Path(dirpath) / fname)
    return files


def _sorted_walk(root: Path, skip_dir_set: set) -> Iterable[tuple]:
    """``os.walk`` equivalent with sorted traversal; prunes skip dirs in place."""
    import os
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in skip_dir_set)
        yield dirpath, dirnames, sorted(filenames)


def _count_in_file(path: Path, pattern: re.Pattern) -> int:
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return 0
    return len(pattern.findall(text))


def scan_flag_refs_by_file(tree: PathLike, code_name: str, seeded_name: str,
                           extra_roots: Iterable[PathLike] = (),
                           exclude_files: Sequence[str] = (),
                           skip_dirs: Sequence[str] = DEFAULT_SKIP_DIRS) -> Mapping[Path, int]:
    """Count references per file.

    Returns ``{absolute_file_path: occurrence_count}`` for files holding at
    least one reference; other files are omitted. Both identifier forms
    (camelCase code name and snake_case seeded name) are matched as whole
    identifiers, in every file under ``tree`` plus ``extra_roots``.
    """
    pattern = _identifier_pattern((code_name, seeded_name))
    result: dict[Path, int] = {}
    for root in _roots_to_scan(tree, extra_roots):
        for path in _iter_source_files(root, exclude_files, skip_dirs):
            n = _count_in_file(path, pattern)
            if n:
                result[path] = result.get(path, 0) + n
    return result


def scan_flag_refs(tree: PathLike, code_name: str, seeded_name: str,
                   extra_roots: Iterable[PathLike] = (),
                   exclude_files: Sequence[str] = ()) -> int:
    """Count total reference occurrences of a flag across the tree.

    A reference is any occurrence of the camelCase ``code_name`` or the
    snake_case ``seeded_name`` as a whole identifier (they appear in code
    as string literals, e.g. ``flags["loyaltyPoints"]`` /
    ``flags.get("loyalty_points")``). Scans ``tree`` plus ``extra_roots``;
    directory trees named in the default skip set
    (node_modules, dist, build, .venv, __pycache__) are never scanned, and
    files in ``exclude_files`` (matched by basename, e.g. ``seed_flags.py``)
    are ignored. Pure + deterministic; a missing tree yields 0.
    """
    per_file = scan_flag_refs_by_file(tree, code_name, seeded_name,
                                      extra_roots=extra_roots,
                                      exclude_files=exclude_files)
    return sum(per_file.values())
