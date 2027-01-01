#!/usr/bin/env python3
"""Tests for orch_cost.py (#444): steps from a transcript, the fit, the rotation spans."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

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

    def test_a_transcript_of_each_form_has_its_bootstrap_and_its_handover(self) -> None:
        """What orchestrators said and wrote before #451, which old transcripts keep, and since."""
        for ready, brief in (
            ("ORCHESTRATOR READY", "orch-orchestrator-1231.src"),
            ("HEPH READY", "orch-heph-1206b.src"),
            ("ATHENA READY", "orch-athena-1206.src"),
        ):
            with self.subTest(ready):
                write = asst("m4", 4000, 9)
                write["message"]["content"] = [
                    {"type": "tool_use", "name": "Write", "input": {"file_path": f"/s/{brief}"}}
                ]
                p = self.transcript(
                    [
                        user("go"),
                        asst("m1", 1000, 5, text="Reading the state."),
                        asst("m2", 2000, 7, text=f"Settled. {ready}"),
                        user("hand over"),
                        asst("m3", 3000, 8),
                        write,
                        asst("m5", 5000, 3),
                    ]
                )
                steps = orch_cost.load(p, W)["steps"]
                self.assertEqual(orch_cost.bootstrap(steps), (0, 1))
                self.assertEqual(orch_cost.handover_out(steps), (2, 4))
        steps = orch_cost.load(
            self.transcript([user("go"), asst("m1", 1, 1, text="the orchestrator is ready")]), W
        )["steps"]
        self.assertIsNone(orch_cost.bootstrap(steps))

    def test_the_sessions_are_found_under_either_name_of_the_file(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = Path(tmp.name)
        (d / "archive").mkdir()
        (d / "archive" / "HEPH-log-1201.md").write_text("Athena 22222222 took over\n")
        text = "the orchestrator 11111111 took over from Heph 33333333\n"
        for name in ("HEPH.md", "ORCHESTRATOR.md"):
            with self.subTest(name), mock.patch.object(orch_cost, "STATE", d):
                (d / name).write_text(text)
                self.assertEqual(
                    orch_cost.heph_ids(), ["11111111", "33333333", "22222222"]
                )
                (d / name).unlink()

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
