"""Pasted passages in prompts, recovered from Claude Code's prompt history.

Transcripts store a prompt with its pastes expanded, newer ones in <pasted_content> tags. For the older ones,
~/.claude/history.jsonl keeps the prompt as displayed, with a placeholder for every paste of several lines; shorter
pastes leave no trace there and count as typed.
"""

import re
from bisect import bisect_left, bisect_right
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from itertools import chain, pairwise
from operator import attrgetter
from pathlib import Path

from jsonl import records

HISTORY = Path.home() / ".claude" / "history.jsonl"
PLACEHOLDER = re.compile(r"\[Pasted text #\d+(?: \+\d+ lines)?\]")
TAGGED = re.compile(r'<pasted_content id="([^"]+)">(.*?)</pasted_content id="\1">', re.S)
PASTE_TAG = re.compile(r'</?pasted_content id="[^"]+">')
WINDOW = timedelta(minutes=2)
BARE_WINDOW = timedelta(seconds=2)


@dataclass(frozen=True)
class Segment:
    text: str
    pasted: bool


@dataclass(frozen=True)
class Displayed:
    """A prompt with pastes as it appeared in the input box, as a pattern whose groups are the pastes."""

    at: datetime
    pattern: re.Pattern
    bare: bool

    def match(self, prompt: str, at: datetime) -> re.Match | None:
        """A prompt without typed words matches any other, so it has to be the one sent at that moment."""
        return self.pattern.fullmatch(prompt) if abs(self.at - at) <= (BARE_WINDOW if self.bare else WINDOW) else None


@dataclass(frozen=True)
class Pastes:
    displayed: tuple[Displayed, ...]

    def segments(self, prompt: str, at: datetime) -> tuple[Segment, ...]:
        if tagged := [found.span(2) for found in TAGGED.finditer(prompt)]:
            return untagged(split(prompt, tagged))
        moments = [d.at for d in self.displayed]
        nearby = self.displayed[bisect_left(moments, at - WINDOW):bisect_right(moments, at + WINDOW)]
        match = next(filter(None, (d.match(prompt, at) for d in nearby)), None)
        return split(prompt, map(match.span, range(1, match.re.groups + 1))) if match else (Segment(prompt, False),)


def load() -> Pastes:
    if not HISTORY.exists():
        return Pastes(())
    found = (
        Displayed(moment(record["timestamp"]), pattern(record["display"]), not PLACEHOLDER.sub("", record["display"]).strip())
        for record in records(HISTORY)
        if isinstance(record.get("display"), str) and PLACEHOLDER.search(record["display"])
        and isinstance(record.get("timestamp"), (int, float))
    )
    return Pastes(tuple(sorted(found, key=attrgetter("at"))))


def moment(milliseconds: float) -> datetime:
    return datetime.fromtimestamp(milliseconds / 1000, tz=timezone.utc)


def pattern(display: str) -> re.Pattern:
    return re.compile("(.+?)".join(map(loose, PLACEHOLDER.split(display.strip()))), re.S)


def loose(typed: str) -> str:
    """The typed words, matched across any change in whitespace the transcript made."""
    return r"\s*" + r"\s+".join(map(re.escape, typed.split())) + r"\s*"


def split(prompt: str, pasted: Iterable[tuple[int, int]]) -> tuple[Segment, ...]:
    bounds = [0, *chain.from_iterable(pasted), len(prompt)]
    pieces = (Segment(prompt[start:end].strip(), number % 2 == 1) for number, (start, end) in enumerate(pairwise(bounds)))
    return tuple(piece for piece in pieces if piece.text)


def untagged(segments: Iterable[Segment]) -> tuple[Segment, ...]:
    """The typed pieces without the halves of the tags around the pastes between them."""
    bare = (Segment(segment.text if segment.pasted else PASTE_TAG.sub("", segment.text).strip(), segment.pasted)
            for segment in segments)
    return tuple(piece for piece in bare if piece.text)
