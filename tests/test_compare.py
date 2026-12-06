"""`agentpace compare` (0.18.0): two plans on one fit, each side exactly as `estimate` prints it."""

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agentpace import cli, paths, render, schema, turns
from agentpace import estimate as est
from tests.synthetic import dataset, row, write_store
from tests.test_skills import BANNED_PHRASES

DRAWS = ("--draws", "300")
TASKS = [
    {"id": "schema", "kind": "feature"},
    {"id": "api", "kind": "feature", "depends_on": ["schema"]},
    {"id": "ui", "kind": "feature", "depends_on": ["schema"]},
    {"id": "docs", "kind": "docs", "depends_on": ["api"]},
    {"id": "review", "kind": "review", "depends_on": ["api", "ui"]},
]
# Words the rulings keep away from the human part and the plan total.
RULED = ("agent time", "not included", "left out", "excluded")


def plan(cap, tasks=TASKS):
    return {"agent_cap": cap, "model": "claude-opus-5-5", "tasks": tasks}


class Compare(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        patch = mock.patch.dict(os.environ, {"AGENTPACE_HOME": str(self.root / "home")})
        patch.start()
        self.addCleanup(patch.stop)
        self.data = self.root / "rows.jsonl"
        write_store(self.data, dataset())

    def write_plan(self, name, document):
        path = self.root / name
        path.write_text(json.dumps(document), encoding="utf-8")
        return str(path)

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def expected_text(self, a, b, extra):
        """The compare output's two side blocks, built from two standalone `estimate` runs."""
        code_a, out_a, err_a = self.run_cli("estimate", a, *extra)
        code_b, out_b, err_b = self.run_cli("estimate", b, *extra)
        self.assertEqual((code_a, code_b), (0, 0))
        self.assertEqual(err_a, err_b)
        return f"Plan A: {a}\n{out_a}\nPlan B: {b}\n{out_b}\n", err_a

    def assert_sides_match(self, a, b, *extra):
        """Each text side equals standalone `estimate` byte for byte, each JSON side equals
        `estimate --json` structurally, and stderr is what `estimate` prints once."""
        sides, estimate_err = self.expected_text(a, b, extra)
        code, out, err = self.run_cli("compare", a, b, *extra)
        self.assertEqual(code, 0, err)
        self.assertTrue(out.startswith(sides), out)
        self.assertTrue(out[len(sides) :].startswith("Plan totals on the session clock"))
        self.assertEqual(err, estimate_err)
        code, compared, err = self.run_cli("compare", a, b, *extra, "--json")
        self.assertEqual(code, 0, err)
        self.assertEqual(err, estimate_err)
        shown = json.loads(compared)
        self.assertEqual(list(shown), ["a", "b"])
        for key, path in (("a", a), ("b", b)):
            _, standalone, _ = self.run_cli("estimate", path, *extra, "--json")
            self.assertEqual(shown[key], json.loads(standalone))
        return out, shown

    def table(self, out):
        return out[out.index("Plan totals on the session clock, side by side:") :]

    def test_sides_match_estimate_with_measured_waits_and_explicit_data(self):
        turns.write_turns(
            paths.turns_file(),
            [
                {"session": "0123456789ab", "week": "2026-W45", "gap_s": gap, "agent_turn_s": 90}
                for gap in (40, 75, 200, 610)
            ],
        )
        a = self.write_plan("a.json", plan(1))
        b = self.write_plan("b.json", plan(4))
        out, shown = self.assert_sides_match(a, b, "--data", str(self.data), *DRAWS)
        self.assertEqual(out.count("Human part (review, testing, decisions"), 2)
        self.assertEqual(out.count(": measured from your history, local."), 2)
        self.assertEqual(out.count("Idle cap: 900 s (--data rows)."), 2)
        for side in shown.values():
            self.assertEqual(side["human"]["status"], "measured")
            sources = [{"source": "--data rows", "seconds": 900}]
            self.assertEqual(side["idle_cap"], {"seconds": 900, "sources": sources})

    def test_sides_match_estimate_with_mixed_and_unknown_idle_caps(self):
        other = self.root / "other.jsonl"
        schema.write_rows(other, dataset(seed=3, sessions=8))
        mixed = self.root / "mixed.jsonl"
        write_store(mixed, dataset(seed=5, sessions=8), idle_cap_s=600)
        a = self.write_plan("a.json", plan(2))
        b = self.write_plan("b.json", plan(3))
        for data in ((self.data, mixed), (self.data, other), (other,)):
            with self.subTest(data=[path.name for path in data]):
                extra = [arg for path in data for arg in ("--data", str(path))]
                _, shown = self.assert_sides_match(a, b, *extra, *DRAWS)
                self.assertIn("idle_cap", shown["a"])
                self.assertEqual(shown["a"]["idle_cap"], shown["b"]["idle_cap"])

    def test_sides_match_estimate_with_experimental_rows_in_the_store(self):
        rows = [
            row(harness=harness, week="2026-W45", offset_s=index)
            for index, harness in enumerate(("opencode", "gemini-cli", "claude-code", "opencode"))
        ]
        # No clock record beside it: the store's idle cap is not recorded.
        schema.write_rows(paths.local_runs(), rows)
        a = self.write_plan("a.json", plan(1))
        b = self.write_plan("b.json", plan(2))
        out, shown = self.assert_sides_match(a, b, *DRAWS)
        self.assertEqual(out.count("not recorded (your local store)"), 2)
        self.assertEqual(shown["a"]["idle_cap"]["sources"][-1]["seconds"], None)
        _, _, err = self.run_cli("compare", a, b, *DRAWS)
        self.assertEqual(err.count("come from experimental adapters (gemini-cli, opencode)"), 1)

    def test_the_seed_alone_shows_no_idle_cap(self):
        a = self.write_plan("a.json", plan(1))
        b = self.write_plan("b.json", plan(3))
        out, shown = self.assert_sides_match(a, b, *DRAWS)
        self.assertNotIn("Idle cap:", out)
        self.assertNotIn("idle_cap", shown["a"])

    def test_warnings_stay_on_both_sides(self):
        tasks = [{"id": "port", "kind": "refactor", "size": "M"}, *TASKS]
        a = self.write_plan("a.json", plan(1, tasks))
        b = self.write_plan("b.json", plan(2, tasks))
        out, shown = self.assert_sides_match(a, b, "--data", str(self.data), *DRAWS)
        self.assertEqual(out.count("\nWarnings:\n"), 2)
        self.assertEqual(out.count("size ignored: stored size is measured after a run"), 2)
        for side in shown.values():
            self.assertTrue(any(note.startswith("size ignored") for note in side["warnings"]))

    def test_identical_plans_give_identical_sides_and_no_group_sentence(self):
        a = self.write_plan("a.json", plan(2))
        b = self.write_plan("b.json", plan(2))
        out, shown = self.assert_sides_match(a, b, "--data", str(self.data), *DRAWS)
        self.assertEqual(shown["a"], shown["b"])
        extra = ("--data", str(self.data), *DRAWS)
        self.assertEqual(self.run_cli("estimate", a, *extra), self.run_cli("estimate", b, *extra))
        table = self.table(out).splitlines()
        for line, name in zip(table[2:5], ("P50", "P80", "P90"), strict=True):
            self.assertTrue(line.startswith(name))
            self.assertTrue(line.endswith("  0 s"), line)
        self.assertEqual(table[6], table[7])
        self.assertNotIn(render.SAME_SESSIONS, out)
        self.assertNotIn(render.DIFFERENT_SESSIONS, out)
        self.assertEqual(table[-1], render.SCENARIO_NOTE)

    def model(self):
        return est.fit(schema.read_dataset([self.data]))

    def test_caps_from_different_recorded_groups(self):
        model = self.model()
        self.assertNotEqual(model.throughput(1), model.throughput(4))
        a = self.write_plan("a.json", plan(1))
        b = self.write_plan("b.json", plan(4))
        code, out, _ = self.run_cli("compare", a, b, "--data", str(self.data), *DRAWS)
        self.assertEqual(code, 0)
        table = self.table(out).splitlines()
        self.assertEqual(table[-2], render.DIFFERENT_SESSIONS)
        self.assertNotIn(render.SAME_SESSIONS, out)
        _, standalone, _ = self.run_cli("estimate", b, "--data", str(self.data), "--json", *DRAWS)
        side = json.loads(standalone)
        self.assertEqual(
            table[7],
            f"agent_cap 4: effective parallelism {side['effective_parallelism']:.2f}, "
            f"from {side['parallelism_sessions']} sessions",
        )
        self.assertTrue(table[6].startswith("agent_cap 1: effective parallelism "))

    def test_caps_in_one_recorded_group(self):
        model = self.model()
        # Above the highest recorded peak, both caps read the last group.
        self.assertIs(model.throughput(5), model.throughput(6))
        a = self.write_plan("a.json", plan(5))
        b = self.write_plan("b.json", plan(6))
        out, shown = self.assert_sides_match(a, b, "--data", str(self.data), *DRAWS)
        for key in ("p50", "p80", "p90", "effective_parallelism", "parallelism_sessions"):
            self.assertEqual(shown["a"][key], shown["b"][key])
        table = self.table(out).splitlines()
        self.assertEqual(table[-2], render.SAME_SESSIONS)
        self.assertNotIn(render.DIFFERENT_SESSIONS, out)
        self.assertEqual(table[5].split(), ["agent_cap", "5", "6"])

    def test_no_recorded_group_prints_no_group_sentence(self):
        single = self.root / "single.jsonl"
        write_store(single, dataset(sessions=40, runs_per_session=1))
        a = self.write_plan("a.json", plan(1))
        b = self.write_plan("b.json", plan(3))
        out, _ = self.assert_sides_match(a, b, "--data", str(single), *DRAWS)
        table = self.table(out).splitlines()
        self.assertEqual(
            table[6:8],
            [
                "agent_cap 1: effective parallelism not learned yet, from 0 sessions",
                "agent_cap 3: effective parallelism not learned yet, from 0 sessions",
            ],
        )
        self.assertNotIn(render.SAME_SESSIONS, out)
        self.assertNotIn(render.DIFFERENT_SESSIONS, out)

    def test_the_table_shows_signed_differences_b_minus_a(self):
        a = self.write_plan("a.json", plan(1, TASKS[:1]))
        b = self.write_plan("b.json", plan(1))
        out, shown = self.assert_sides_match(a, b, "--data", str(self.data), *DRAWS)
        table = self.table(out).splitlines()
        self.assertEqual(table[1].split(), ["A", "B", "B", "minus", "A"])
        for line, key in zip(table[2:5], ("p50", "p80", "p90"), strict=True):
            first, second = shown["a"][key], shown["b"][key]
            self.assertGreater(second, first)
            self.assertEqual(
                line.split(),
                [
                    key.upper(),
                    *render.duration(first).split(),
                    *render.duration(second).split(),
                    *("+" + render.duration(second - first)).split(),
                ],
            )
        code, out, _ = self.run_cli("compare", b, a, "--data", str(self.data), *DRAWS)
        self.assertEqual(code, 0)
        self.assertIn("-" + render.duration(shown["b"]["p90"] - shown["a"]["p90"]), out)

    def test_the_fixed_sentences(self):
        self.assertEqual(
            render.SCENARIO_NOTE,
            "The table is a scenario difference between two plans on the same data, not a proven "
            "saving, a linear speedup or a calendar deadline.",
        )
        self.assertEqual(
            render.DIFFERENT_SESSIONS,
            "The two caps take their parallelism from different recorded sessions; the gap "
            "between the totals rests on those sessions alone.",
        )
        self.assertEqual(
            render.SAME_SESSIONS,
            "Both caps use the same recorded sessions, so the totals match; the data cannot tell "
            "these caps apart.",
        )

    def test_no_banned_wording(self):
        a = self.write_plan("a.json", plan(1))
        b = self.write_plan("b.json", plan(4))
        code, out, err = self.run_cli("compare", a, b, "--data", str(self.data), *DRAWS)
        self.assertEqual(code, 0)
        for phrase in BANNED_PHRASES:
            with self.subTest(phrase=phrase):
                self.assertNotIn(phrase.lower(), (out + err).lower())
        table = self.table(out).lower()
        self.assertIn("on the session clock", table)
        for phrase in (*RULED, "human"):
            with self.subTest(phrase=phrase):
                self.assertNotIn(phrase, table)

    def test_estimate_only_flags_are_refused(self):
        a = self.write_plan("a.json", plan(1))
        b = self.write_plan("b.json", plan(2))
        for flag in (
            ("--record",),
            ("--quoted", "3 weeks"),
            ("--review-capacity", "4 PRs a day"),
            ("--plan-name", "auth API"),
            ("--revises", "3f9c21ab"),
            ("--use-size",),
            ("--turns", str(self.data)),
            ("--example",),
        ):
            with self.subTest(flag=flag[0]):
                with self.assertRaises(SystemExit) as raised:
                    self.run_cli("compare", a, b, "--data", str(self.data), *flag)
                self.assertEqual(raised.exception.code, 2)
        self.assertFalse(paths.forecasts_file().exists())

    def test_bad_plans_exit_2_and_print_nothing(self):
        good = self.write_plan("a.json", plan(1))
        broken = self.root / "broken.json"
        broken.write_text("{", encoding="utf-8")
        empty = self.write_plan("empty.json", {"agent_cap": 1})
        cases = {
            "missing": (good, str(self.root / "none.json"), "plan B: no plan file at that path"),
            "folder": (str(self.root), good, "plan A: no plan file at that path"),
            "not json": (good, str(broken), "plan B: the plan is not valid JSON"),
            "no tasks": (empty, good, 'plan A: a plan is an object with a "tasks" list'),
        }
        for case, (a, b, message) in cases.items():
            with self.subTest(case=case):
                code, out, err = self.run_cli("compare", a, b, "--data", str(self.data))
                self.assertEqual((code, out), (2, ""))
                self.assertEqual(err, f"agentpace: {message}\n")

    def test_the_same_refusals_as_estimate(self):
        a = self.write_plan("a.json", plan(1))
        missing = ("--data", str(self.root / "nowhere.jsonl"))
        for extra in (("--draws", "50"), missing):
            with self.subTest(extra=extra):
                code, out, err = self.run_cli("compare", a, a, *extra)
                expected = self.run_cli("estimate", a, *extra)
                self.assertEqual((code, out, err), expected)
                self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
