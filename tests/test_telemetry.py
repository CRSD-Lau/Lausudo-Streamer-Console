from __future__ import annotations

import unittest

from streamer_console.telemetry import extract_tiktok_telemetry


class TikTokTelemetryTests(unittest.TestCase):
    def test_viewer_updates_accept_numeric_and_compact_counts(self) -> None:
        numeric = extract_tiktok_telemetry(
            {"type": "tiktok", "event": "viewer_update", "meta": 128}
        )
        compact = extract_tiktok_telemetry(
            {"type": "tiktok", "event": "viewer_update", "meta": "1.2K"}
        )
        self.assertEqual((numeric.kind, numeric.value), ("tiktok_viewers", 128))
        self.assertEqual((compact.kind, compact.value), ("tiktok_viewers", 1200))

    def test_follow_requires_a_viewer_identity(self) -> None:
        follow = extract_tiktok_telemetry(
            {"type": "tiktok", "event": "followed", "chatname": "Sarah"}
        )
        notice = extract_tiktok_telemetry(
            {"type": "tiktok", "event": "followed", "chatname": ""}
        )
        self.assertEqual((follow.kind, follow.value), ("tiktok_follow", 1))
        self.assertIsNone(notice)

    def test_like_uses_explicit_or_text_count_and_otherwise_one(self) -> None:
        explicit = extract_tiktok_telemetry(
            {"type": "tiktok", "event": "liked", "repeatCount": 4}
        )
        text = extract_tiktok_telemetry(
            {"type": "tiktok", "event": "liked", "chatmessage": "sent likes × 12"}
        )
        ordinary = extract_tiktok_telemetry(
            {"type": "tiktok", "event": "liked", "chatname": "John"}
        )
        self.assertEqual(explicit.value, 4)
        self.assertEqual(text.value, 12)
        self.assertEqual(ordinary.value, 1)

    def test_count_parsing_accepts_normal_collector_variants(self) -> None:
        for value, expected in (
            ("1,234", 1234),
            (" 1 234 ", 1234),
            ("1.25 M", 1_250_000),
            ("2\tK", 2000),
            ("2B", 2_000_000_000),
            (12.9, 12),
            (-12, 0),
        ):
            with self.subTest(value=value):
                update = extract_tiktok_telemetry(
                    {"type": "tiktok", "event": "viewers", "meta": {"count": value}}
                )
                self.assertIsNotNone(update)
                self.assertEqual(update.value, expected)

    def test_malformed_and_non_finite_counts_do_not_break_ingestion(self) -> None:
        for value in (
            ",",
            ".",
            "1..2",
            "1\t2",
            float("inf"),
            float("-inf"),
            float("nan"),
            10 ** 500,
            1e308,
            "9" * 64,
            {"unexpected": 10},
            "9" * 50_000,
            "," + " " * 50_000,
        ):
            with self.subTest(value_type=type(value).__name__):
                self.assertIsNone(
                    extract_tiktok_telemetry(
                        {"type": "tiktok", "event": "viewer_update", "meta": value}
                    )
                )

    def test_like_count_keeps_first_matching_notice(self) -> None:
        for text, expected in (
            ("sent likes x 12", 12),
            ("x1,234 more", 1234),
            ("42 LIKES, then x8", 42),
            ("2 likes x 12", 2),
            ("not 99 likelihood, then X 8", 8),
            ("x \tX 17", 17),
            ("zero 0 likes", 1),
            ("123 wrong x2", 2),
        ):
            with self.subTest(text=text):
                update = extract_tiktok_telemetry(
                    {"type": "tiktok", "event": "like", "chatmessage": text}
                )
                self.assertEqual(update.value, expected)

    def test_hostile_like_notices_and_explicit_invalid_counts_are_bounded(self) -> None:
        for text in (
            "9" * 4_000 + " nope",
            "9" * 50_000 + " likes",
            "x" + "9" * 50_000,
            "1" + " " * 50_000 + "likes",
            "x" + "9" * 3_000,
            "x" + "9" * 64,
        ):
            with self.subTest(length=len(text)):
                update = extract_tiktok_telemetry(
                    {"type": "tiktok", "event": "like", "delta": float("nan"),
                     "chatmessage": text}
                )
                self.assertEqual(update.value, 1)
        self.assertEqual(
            extract_tiktok_telemetry(
                {"type": "tiktok", "event": "like", "chatmessage": "9" * 3_000 + " nope x 7"}
            ).value,
            7,
        )

    def test_regular_chat_and_other_platforms_are_not_telemetry(self) -> None:
        self.assertIsNone(
            extract_tiktok_telemetry(
                {"type": "tiktok", "event": False, "chatname": "A", "chatmessage": "hi"}
            )
        )
        self.assertIsNone(
            extract_tiktok_telemetry(
                {"type": "twitch", "event": "follow", "chatname": "A"}
            )
        )


if __name__ == "__main__":
    unittest.main()
