"""Small, bounded audience telemetry extracted from Social Stream records.

Telemetry is deliberately separate from the normalized chat model. TikTok
viewer and like events can therefore drive counters without re-introducing
noisy platform notices into the conversation feed.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping


@dataclass(frozen=True, slots=True)
class TelemetryUpdate:
    kind: str
    value: int
    source_id: str = ""


_FALSE_LIKE = {"", "0", "false", "none", "null", "off", "no"}
# Counts and collector notices are small fields, not arbitrary-length integers.
_MAX_COUNT_CHARS = 64
# This is far beyond any platform audience metric, and keeps numeric payloads
# safe for UI formatting and downstream arithmetic.
_MAX_COUNT_VALUE = 1_000_000_000_000_000
_MAX_LIKE_TEXT_CHARS = 4_096
_MULTIPLIERS = {"k": 1_000, "m": 1_000_000, "b": 1_000_000_000}


def extract_tiktok_telemetry(payload: Mapping[str, Any]) -> TelemetryUpdate | None:
    """Return a supported TikTok metric update from a raw SSN payload."""

    platform = str(payload.get("type", payload.get("platform", "")) or "").strip().casefold()
    if platform not in {"tiktok", "tik tok", "tt", "tiktok live"}:
        return None
    event = _event_name(payload)
    source_id = str(
        payload.get("id", payload.get("message_id", payload.get("event_id", "")))
        or ""
    ).strip()
    if event in {"viewer_update", "viewer_updates", "viewers", "viewer"}:
        value = _viewer_value(payload.get("meta"))
        return (
            TelemetryUpdate("tiktok_viewers", value, source_id)
            if value is not None
            else None
        )
    if event in {"follow", "followed", "new_follower"}:
        # A source ID or named viewer is required so generic system text cannot
        # inflate the session tally.
        identity = str(
            payload.get("userid", payload.get("chatname", payload.get("username", "")))
            or ""
        ).strip()
        return TelemetryUpdate("tiktok_follow", 1, source_id) if identity else None
    if event in {"like", "liked"}:
        return TelemetryUpdate("tiktok_like", _like_increment(payload), source_id)
    return None


def _event_name(payload: Mapping[str, Any]) -> str:
    for key in ("event", "eventType", "event_type"):
        raw = payload.get(key)
        if isinstance(raw, str):
            value = raw.strip().casefold()
            if value not in _FALSE_LIKE:
                return value
    return ""


def _viewer_value(meta: Any) -> int | None:
    if isinstance(meta, Mapping):
        for key in ("tiktok", "viewers", "viewer_count", "viewerCount", "count"):
            if key in meta:
                return _parse_count(meta[key])
        return None
    return _parse_count(meta)


def _parse_count(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        try:
            count = max(0, int(value))
            return count if count <= _MAX_COUNT_VALUE else None
        except (OverflowError, ValueError):
            return None
    if not isinstance(value, str):
        return None
    # Accept the same decimal/comma text and K/M/B suffixes without
    # backtracking over overlapping whitespace repetitions.
    text = value
    if len(text) > _MAX_COUNT_CHARS:
        return None
    text = text.replace(" ", "").strip()
    multiplier = _MULTIPLIERS.get(text[-1:].casefold(), 1)
    if multiplier != 1:
        text = text[:-1].rstrip()
    digits = text.replace(",", "")
    if not digits or any(not ch.isdecimal() and ch != "." for ch in digits):
        return None
    try:
        count = max(0, int(float(digits) * multiplier))
        return count if count <= _MAX_COUNT_VALUE else None
    except (OverflowError, ValueError):
        return None


def _like_text_count(text: str) -> int | None:
    """Read the first supported count from a short collector notice in one pass."""
    if len(text) > _MAX_LIKE_TEXT_CHARS:
        return None

    size = len(text)
    pos = 0
    while pos < size:
        prefixed = text[pos] in "xX\u00d7"
        if prefixed:
            pos += 1
            while pos < size and text[pos].isspace():
                pos += 1
        if pos >= size:
            break
        if not text[pos].isdecimal():
            # Revisit a non-digit after an x marker: it could itself be an x.
            if not prefixed:
                pos += 1
            continue
        start = pos
        while pos < size and (text[pos].isdecimal() or text[pos] == ","):
            pos += 1
        end = pos
        if not prefixed:
            # The unprefixed grammar requires whitespace followed by "like(s)"
            # and a word boundary. Skip each digit run and whitespace run once.
            while pos < size and text[pos].isspace():
                pos += 1
            if pos == end or text[pos : pos + 4].casefold() != "like":
                continue
            after_word = pos + 4
            if text[after_word : after_word + 1].casefold() == "s":
                after_word += 1
            if after_word < size and (
                text[after_word].isalnum() or text[after_word] == "_"
            ):
                continue

        if end - start > _MAX_COUNT_CHARS:
            # Reject the whole token rather than inventing a truncated count.
            continue
        count = max(1, int(text[start:end].replace(",", "")))
        if count <= _MAX_COUNT_VALUE:
            return count
    return None


def _like_increment(payload: Mapping[str, Any]) -> int:
    # Prefer an explicit delta when a collector supplies one. TikTok's standard
    # DOM event usually has no count, in which case one captured like event is
    # one increment.
    for source in (payload, payload.get("meta")):
        if not isinstance(source, Mapping):
            continue
        for key in ("delta", "increment", "repeat_count", "repeatCount"):
            parsed = _parse_count(source.get(key))
            if parsed is not None and parsed > 0:
                return parsed
    text = str(payload.get("chatmessage", payload.get("message", "")) or "")
    return _like_text_count(text) or 1
