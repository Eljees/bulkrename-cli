"""Turning an old file name into a new one. Nothing here touches the disk."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Dict, Optional, Tuple

NUMBER = "{n}"


def _title(text: str) -> str:
    # str.title() would turn "don't" into "Don'T".
    return re.sub(r"[^\W\d_]+(?:['\u2019][^\W\d_]+)*", lambda m: m.group().capitalize(), text)


def _join_words(separator: str) -> Callable[[str], str]:
    return lambda text: re.sub(r"[\s_-]+", separator, text.strip()).lower()


CASES: Dict[str, Callable[[str], str]] = {
    "lower": str.lower,
    "upper": str.upper,
    "title": _title,
    "snake": _join_words("_"),
    "kebab": _join_words("-"),
}


def split_name(name: str) -> Tuple[str, str]:
    """Split ``photo.jpg`` into ``("photo", ".jpg")``; dotfiles have no extension."""
    stem, dot, extension = name.rpartition(".")
    if not dot or not extension or not stem.strip("."):
        return name, ""
    return stem, "." + extension


@dataclass(frozen=True)
class Rules:
    """The requested changes, applied in the order the fields are listed."""

    name: Optional[str] = None
    find: Optional[str] = None
    replace: str = ""
    literal: bool = False
    ignore_case: bool = False
    case: Optional[str] = None
    prefix: str = ""
    suffix: str = ""
    include_extension: bool = False
    start: int = 1
    step: int = 1
    pad: int = 1

    def __post_init__(self) -> None:
        if self.find is None and self.replace:
            raise ValueError("--replace needs --find")
        if self.find == "":
            raise ValueError("--find cannot be empty")
        if not (self.name is not None or self.find or self.case or self.prefix or self.suffix):
            raise ValueError("nothing to do: use --find, --name, --case, --prefix or --suffix")
        if self.start < 0 or self.step < 1 or self.pad < 1:
            raise ValueError("--start must be 0 or more; --step and --pad must be 1 or more")
        if self.find is not None:
            try:
                self._pattern()
            except re.error as exc:
                raise ValueError(f"invalid regular expression: {exc}") from exc

    def _pattern(self) -> re.Pattern[str]:
        assert self.find is not None
        source = re.escape(self.find) if self.literal else self.find
        return re.compile(source, re.IGNORECASE if self.ignore_case else 0)

    def selects(self, name: str) -> bool:
        """Whether a file takes part; with --find only matching names do."""
        if self.find is None:
            return True
        return self._pattern().search(self._subject(name)) is not None

    def _subject(self, name: str) -> str:
        return name if self.include_extension else split_name(name)[0]

    def apply(self, name: str, index: int) -> str:
        """Return the new name for the ``index``-th selected file."""
        number = str(self.start + index * self.step).zfill(self.pad)
        stem, extension = split_name(name)
        if self.name is not None:
            stem = self.name.replace(NUMBER, number)
        text = stem + extension if self.include_extension else stem
        if self.find is not None:
            text = self._substitute(text, number)
        if self.case is not None:
            text = CASES[self.case](text)
        if self.include_extension:
            stem, extension = split_name(text)
        else:
            stem = text
        prefix = self.prefix.replace(NUMBER, number)
        suffix = self.suffix.replace(NUMBER, number)
        return f"{prefix}{stem}{suffix}{extension}"

    def _substitute(self, text: str, number: str) -> str:
        previous_end = -1

        def expand(match: re.Match[str]) -> str:
            nonlocal previous_end
            # ".*" also matches the empty string after the text it just
            # consumed; replacing that too would insert the replacement twice.
            repeated = match.start() == match.end() == previous_end
            previous_end = match.end()
            return "" if repeated else self._expand(match, number)

        return self._pattern().sub(expand, text)

    def _expand(self, match: re.Match[str], number: str) -> str:
        # Expanding around {n} keeps "\1{n}" from being read as group 11.
        parts = self.replace.split(NUMBER)
        if self.literal:
            return number.join(parts)
        try:
            return number.join([match.expand(part) for part in parts])
        except (re.error, IndexError) as exc:
            raise ValueError(f"invalid replacement {self.replace!r}: {exc}") from exc
