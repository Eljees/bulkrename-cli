"""Finding files, planning renames, and carrying them out without data loss."""

from __future__ import annotations

import json
import os
import re
import sys
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

from bulkrename_cli.rules import Rules, split_name

LOG_PREFIX = ".bulkrename-undo-"
TEMP_PREFIX = ".bulkrename-tmp-"
LOG_VERSION = 1

_WINDOWS_RESERVED = re.compile(r"(con|prn|aux|nul|com[1-9]|lpt[1-9])(\..*)?", re.IGNORECASE)


class RenameError(Exception):
    """The operation was refused, or failed and was rolled back."""


class RollbackError(RenameError):
    """The operation failed and some files could not be put back."""


@dataclass(frozen=True)
class Rename:
    source: Path
    target: Path
    # Used to step aside when the target is still occupied by another source.
    temp: Path


def make_rename(source: Path, target: Path) -> Rename:
    return Rename(source, target, source.with_name(f"{TEMP_PREFIX}{uuid.uuid4().hex}"))


# --- finding files -------------------------------------------------------


def natural_key(path: Path) -> List[Tuple[int, int, str]]:
    """Sort ``img2`` before ``img10``."""
    parts = re.split(r"([0-9]+)", str(path).casefold())
    return [(1, int(part), "") if i % 2 else (0, 0, part) for i, part in enumerate(parts)]


def find_files(
    root: Path,
    extensions: Iterable[str] = (),
    recursive: bool = False,
    hidden: bool = False,
) -> List[Path]:
    """List the files below ``root`` in natural order. Folders are never renamed."""
    wanted = {"." + extension.strip().lstrip(".").lower() for extension in extensions}

    def fail(error: OSError) -> None:
        raise RenameError(f"cannot read folder: {error}")

    found = []
    for folder, subfolders, names in os.walk(root, onerror=fail):
        if not recursive:
            subfolders.clear()
        elif not hidden:
            subfolders[:] = [name for name in subfolders if not name.startswith(".")]
        for name in names:
            if name.startswith((LOG_PREFIX, TEMP_PREFIX)):
                continue
            if name.startswith(".") and not hidden:
                continue
            if wanted and split_name(name)[1].lower() not in wanted:
                continue
            found.append(Path(folder, name))
    return sorted(found, key=lambda path: (natural_key(path), str(path)))


# --- planning ------------------------------------------------------------


def plan_renames(files: Sequence[Path], rules: Rules) -> List[Rename]:
    """Return the renames that change something."""
    selected = [path for path in files if rules.selects(path.name)]
    renames = []
    for index, path in enumerate(selected):
        new_name = rules.apply(path.name, index)
        if new_name == path.name:
            continue
        problem = name_problem(new_name)
        if problem:
            raise RenameError(f"{path.name!r} cannot become {new_name!r}: {problem}")
        renames.append(make_rename(path, path.with_name(new_name)))
    return renames


def name_problem(name: str, windows: Optional[bool] = None) -> Optional[str]:
    """Explain why ``name`` is not a usable file name, or return None."""
    windows = sys.platform == "win32" if windows is None else windows
    if not name or name in (".", ".."):
        return "the name would be empty"
    if "/" in name or "\\" in name or "\0" in name:
        return "names cannot contain a path separator"
    if name.startswith((LOG_PREFIX, TEMP_PREFIX)):
        return "this prefix is reserved for bulkrename's own files"
    if len(os.fsencode(name)) > 255:
        return "the name is too long"
    if windows:
        if re.search(r'[<>:"|?*\x00-\x1f]', name):
            return "Windows does not allow this character"
        if name.endswith((" ", ".")):
            return "Windows does not allow a trailing space or dot"
        if _WINDOWS_RESERVED.fullmatch(name):
            return "the name is reserved by Windows"
    return None


class _PathKeys:
    """Compare paths the way their file system does."""

    def __init__(self, renames: Sequence[Rename]) -> None:
        self._ignores_case: Dict[Path, bool] = {}
        for rename in renames:
            folder, name = rename.source.parent, rename.source.name
            swapped = rename.source.with_name(name.swapcase())
            if folder in self._ignores_case or swapped.name == name:
                continue
            try:
                self._ignores_case[folder] = os.path.samestat(
                    os.lstat(rename.source), os.lstat(swapped)
                )
            except OSError:
                self._ignores_case[folder] = False

    def __call__(self, path: Path) -> Tuple[Path, str]:
        ignores_case = self._ignores_case.get(path.parent, False)
        return path.parent, path.name.casefold() if ignores_case else path.name


def find_collisions(renames: Sequence[Rename]) -> List[str]:
    """Describe every target that is claimed twice or already taken."""
    key = _PathKeys(renames)
    sources = {key(rename.source) for rename in renames}
    claimed: Dict[Tuple[Path, str], Rename] = {}
    problems = []
    for rename in renames:
        target = key(rename.target)
        if target in claimed:
            first = claimed[target].source.name
            problems.append(
                f"{first!r} and {rename.source.name!r} would both become {rename.target.name!r}"
            )
            continue
        claimed[target] = rename
        if target not in sources and os.path.lexists(rename.target):
            problems.append(
                f"{rename.source.name!r} would overwrite the existing {rename.target.name!r}"
            )
    return problems


# --- executing -----------------------------------------------------------


def _move(source: Path, target: Path) -> None:
    # os.rename silently replaces files on POSIX, so look right before moving.
    if os.path.lexists(target):
        raise FileExistsError(f"{str(target)!r} already exists")
    os.rename(source, target)


def execute(renames: Sequence[Rename]) -> None:
    """Perform all renames, or put everything back and raise RenameError."""
    problems = find_collisions(renames)
    if problems:
        raise RenameError("; ".join(problems))
    key = _PathKeys(renames)
    sources: Set[Tuple[Path, str]] = {key(rename.source) for rename in renames}
    # Swaps, chains and case-only changes need their sources out of the way.
    staged = [rename for rename in renames if key(rename.target) in sources]
    direct = [rename for rename in renames if key(rename.target) not in sources]
    moves = (
        [(rename.source, rename.temp) for rename in staged]
        + [(rename.source, rename.target) for rename in direct]
        + [(rename.temp, rename.target) for rename in staged]
    )
    done: List[Tuple[Path, Path]] = []
    try:
        for source, target in moves:
            _move(source, target)
            done.append((source, target))
    except BaseException as exc:
        stuck = []
        for source, target in reversed(done):
            try:
                _move(target, source)
            except OSError:
                stuck.append(str(target))
        if stuck:
            raise RollbackError(
                f"{exc}; could not restore: {', '.join(stuck)} (try --undo --apply)"
            ) from exc
        if not isinstance(exc, OSError):
            raise
        raise RenameError(f"{exc}; all changes were rolled back") from exc


# --- undo log ------------------------------------------------------------


def _write_log(path: Path, root: Path, renames: Sequence[Rename], complete: bool) -> None:
    entries = [
        {
            "folder": rename.source.parent.relative_to(root).as_posix(),
            "old": rename.source.name,
            "new": rename.target.name,
            "temp": rename.temp.name,
        }
        for rename in renames
    ]
    data = {"version": LOG_VERSION, "complete": complete, "renames": entries}
    # Written aside first, so that a crash never leaves a truncated log.
    draft = path.with_name(f"{TEMP_PREFIX}{uuid.uuid4().hex}")
    try:
        draft.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        os.replace(draft, path)
    except OSError:
        if draft.exists():
            draft.unlink()
        raise


def apply_renames(root: Path, renames: Sequence[Rename]) -> Path:
    """Execute ``renames`` and return the undo log written to ``root``."""
    problems = find_collisions(renames)
    if problems:
        raise RenameError("; ".join(problems))
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
    log = root / f"{LOG_PREFIX}{stamp}.json"
    try:
        # Logged before the first rename: a killed process can still be undone.
        _write_log(log, root, renames, complete=False)
    except OSError as exc:
        raise RenameError(f"nothing was renamed, cannot write the undo log: {exc}") from exc
    try:
        execute(renames)
    except RollbackError:
        raise  # Keep the log: it is what can still bring the files back.
    except BaseException:
        log.unlink()
        raise
    try:
        _write_log(log, root, renames, complete=True)
    except OSError:
        pass  # The first version of the log is still good enough to undo.
    return log


def latest_log(root: Path) -> Path:
    logs = sorted(root.glob(f"{LOG_PREFIX}*.json"))
    if not logs:
        raise RenameError(f"no undo log found in {str(root)!r}")
    return logs[-1]


def plan_undo(log: Path) -> Tuple[List[Rename], List[str]]:
    """Return the renames that revert ``log``, and the names that are gone."""
    try:
        data = json.loads(log.read_text(encoding="utf-8"))
        if data["version"] != LOG_VERSION:
            raise ValueError(f"unsupported version {data['version']!r}")
        complete = bool(data["complete"])
        entries = [
            (Path(entry["folder"]), entry["old"], entry["new"], entry["temp"])
            for entry in data["renames"]
        ]
        for folder, *names in entries:
            # A log must not be able to reach files outside its own folder.
            if folder.is_absolute() or folder.drive or ".." in folder.parts:
                raise ValueError(f"unsafe folder {str(folder)!r}")
            if any(n in ("", "..") or "\\" in n or Path(n).name != n for n in names):
                raise ValueError("unsafe file name")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise RenameError(f"cannot use undo log {log.name}: {exc}") from exc

    renames, missing = [], []
    for folder, old, new, temp in entries:
        base = log.parent / folder
        if os.path.lexists(base / temp):
            renames.append(make_rename(base / temp, base / old))
        elif not complete and os.path.lexists(base / old):
            continue  # The interrupted run never got to this file.
        elif os.path.lexists(base / new):
            # Reusing the logged temporary name keeps an interrupted undo repeatable.
            renames.append(Rename(base / new, base / old, base / temp))
        else:
            missing.append(str(folder / new))
    return renames, missing
