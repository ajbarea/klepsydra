#!/usr/bin/env python3
"""Tests for orch_cost.py (#444): steps from a transcript, the fit, the rotation spans."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import orch_cost  # noqa: E402

W = {"input": 1.0, "w5m": 1.25, "w1h": 2.0, "read": 0.05, "output": 5.0}


def asst(mid: str, read: int, out: int, text: str = "", w1h: int = 0) -> dict:
    return {
        "type": "assistant",
        "timestamp": "2026-12-02T10:00:00Z",
        "message": {
            "id": mid,
            "model": "claude-opus-5-5",
            "content": [{"type": "text", "text": text}] if text else [],
            "usage": {
                "input_tokens": 10,
                "cache_read_input_tokens": read,
                "cache_creation_input_tokens": w1h,
                "cache_creation": {
                    "ephemeral_1h_input_tokens": w1h,
                    "ephemeral_5m_input_tokens": 0,
                },
                "output_tokens": out,
            },
        },
    }


def user(text: str) -> dict:
    return {"type": "user", "message": {"content": text}}


class LoadTest(unittest.TestCase):
    def transcript(self, entries: list[dict]) -> Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = Path(tmp.name)
        p = d / "aaaaaaaa-0000-4000-8000-000000000001.jsonl"
        p.write_text("\n".join(json.dumps(e) for e in entries) + "\nnot json\n")
        return p

    def test_one_step_per_message_id(self) -> None:
        p = self.transcript(
            [
                user("go"),
                asst("m1", 1000, 5),
                asst("m1", 1000, 40),  # the same call, streamed further
                {"type": "system", "subtype": "compact_boundary"},
                user("next"),
                asst("m2", 2000, 7, text="ATHENA READY", w1h=100),
                {
                    "type": "assistant",
                    "message": {"id": "s", "model": "<synthetic>", "usage": {}},
                },
            ]
        )
        r = orch_cost.load(p, W)
        steps = r["steps"]
        self.assertEqual(len(steps), 2)
        self.assertEqual(steps[0]["output"], 40)
        self.assertEqual(steps[0]["ctx"], 1010)
        self.assertEqual(steps[0]["ite"], 10 + 0.05 * 1000 + 5 * 40)
        self.assertEqual(steps[1]["w1h"], 100)
        self.assertEqual((steps[0]["turn"], steps[1]["turn"]), (1, 2))
        self.assertEqual((steps[0]["epoch"], steps[1]["epoch"]), (0, 1))
        self.assertEqual(r["compactions"], 1)
        self.assertEqual(orch_cost.bootstrap(steps), (0, 1))

    def test_older_transcript_without_split_counts_as_5m(self) -> None:
        e = asst("m1", 0, 0)
        del e["message"]["usage"]["cache_creation"]
        e["message"]["usage"]["cache_creation_input_tokens"] = 400
        s = orch_cost.load(self.transcript([e]), W)["steps"][0]
        self.assertEqual((s["w5m"], s["w1h"]), (400, 0))


class FitTest(unittest.TestCase):
    def test_recovers_a_line(self) -> None:
        xs = [100_000.0, 200_000.0, 300_000.0, 400_000.0]
        a, b = orch_cost.fit(xs, [5000 + 0.05 * x for x in xs])
        self.assertAlmostEqual(a, 5000, places=6)
        self.assertAlmostEqual(b, 0.05, places=9)

    def test_flat_x_gives_zero_slope(self) -> None:
        self.assertEqual(orch_cost.fit([1.0, 1.0], [2.0, 4.0]), (3.0, 0.0))

    def test_growth_skips_compactions(self) -> None:
        steps = [
            {"epoch": 0, "ctx": 100},
            {"epoch": 0, "ctx": 300},
            {"epoch": 1, "ctx": 50},
            {"epoch": 1, "ctx": 150},
        ]
        self.assertEqual(orch_cost.growth(steps), (300, 2))


if __name__ == "__main__":
    unittest.main()
