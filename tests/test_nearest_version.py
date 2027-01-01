"""The nearest recorded version of a model's line, and short names, at the plan boundary (ruling
for 0.20, point 1; `model-line-v1`). Synthetic rows only; nothing here came from a real run."""

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agentpace import claims, cli, model_line, paths, render, schema, tokens
from agentpace import estimate as est
from tests.synthetic import row, write_store

OPUS, SONNET = "claude-opus-5-5", "claude-sonnet-5-5"
NEXT = "claude-opus-5-6"
MEDIANS = (
    "The median feature run took 45 s with claude-sonnet-5-5 (n=50) and 10 min with "
    "claude-opus-5-5 (n=40)."
)
M2 = (
    "claude-opus-5-6 has no recorded run for bugfix, feature, review. For these, this is the "
    "range of claude-opus-5-5, the version before it, not a forecast for claude-opus-5-6."
)
M2_DOCS = (
    "claude-opus-5-6 has no recorded run for docs. For these, this is the range of "
    "claude-opus-5-3, the version before it, not a forecast for claude-opus-5-6."
)
M3 = (
    "gpt-6.1-sol has no recorded run for feature, and no other version of its line has one, so "
    f"this mixes models. {MEDIANS} Its recorded runs are under: other x normal (35), "
    "review x low (4)."
)
M4 = (
    '"opus" names no version, so it is read as claude-opus-5-5, the newest recorded version of '
    "that line."
)


def cell_rows(model, kind, risk, count, seconds, start):
    """`count` runs of one cell, all `seconds` long, two to a session, tokens by duration."""
    return [
        row(
            model=model,
            task_kind=kind,
            risk=risk,
            duration_s=seconds,
            tokens=seconds * 10,
            batch=f"{start + i // 2:012x}",
            offset_s=(i % 2) * seconds,
            parallel_agents=2,
        )
        for i in range(count)
    ]


def rows():
    return [
        *cell_rows(OPUS, "feature", "normal", 40, 600, 0x100),
        *cell_rows(OPUS, "review", "low", 40, 120, 0x200),
        *cell_rows(OPUS, "bugfix", "normal", 3, 300, 0x300),
        *cell_rows(OPUS, "other", "normal", 2, 300, 0x310),
        *cell_rows("claude-opus-5-3", "docs", "normal", 6, 60, 0x400),
        *cell_rows("claude-opus-5-3", "feature", "normal", 2, 900, 0x410),
        *cell_rows(SONNET, "feature", "normal", 50, 45, 0x500),
        *cell_rows(SONNET, "tests", "normal", 10, 30, 0x600),
        *cell_rows("gpt-6.1-sol", "other", "normal", 35, 200, 0x700),
        *cell_rows("gpt-6.1-sol", "review", "low", 4, 100, 0x800),
        *cell_rows("gpt-6-sol", "other", "normal", 3, 150, 0x900),
    ]


def task(task_id, kind, model, **extra):
    return est.Task(task_id, kind, risk=extra.pop("risk", "normal"), model=model, **extra)


class Definition(unittest.TestCase):
    """Line, version and stand-in, as `experiments/model_line/PROTOCOL.md` defines them."""

    def test_lines_and_versions(self):
        self.assertEqual(model_line.parse("claude-opus-5-5"), ("claude-opus", (5, 5)))
        self.assertEqual(model_line.parse("gpt-6.1-sol"), ("gpt-sol", (6, 1)))
        self.assertEqual(model_line.parse("gpt-6-sol"), ("gpt-sol", (6,)))
        self.assertEqual(model_line.parse("claude-3-5-sonnet"), ("claude-sonnet", (3, 5)))
        for name in ("other", "o3", "mystery"):
            self.assertIsNone(model_line.parse(name))

    CELLS = frozenset(
        {
            ("feature", "normal", "claude-opus-5-3"),
            ("feature", "normal", "claude-opus-5-5"),
            ("feature", "normal", "claude-opus-5-9"),
            ("feature", "normal", "claude-opus-5-10"),
            ("feature", "normal", "claude-sonnet-5-6"),
            ("review", "low", "claude-opus-6"),
            ("other", "normal", "gpt-6-sol"),
            ("other", "normal", "gpt-6.2-sol"),
        }
    )

    def stand_in(self, kind, risk, asked):
        return model_line.stand_in(self.CELLS, kind, risk, asked)

    def test_the_nearest_earlier_version_of_the_same_line(self):
        self.assertEqual(self.stand_in("feature", "normal", NEXT), OPUS)
        self.assertEqual(self.stand_in("feature", "normal", "claude-opus-6-1"), "claude-opus-5-10")
        self.assertEqual(self.stand_in("review", "low", "claude-opus-7"), "claude-opus-6")
        self.assertEqual(self.stand_in("other", "normal", "gpt-6.1-sol"), "gpt-6-sol")

    def test_else_the_nearest_later_one(self):
        self.assertEqual(self.stand_in("feature", "normal", "claude-opus-5-1"), "claude-opus-5-3")
        self.assertEqual(self.stand_in("review", "low", "claude-opus-5-5"), "claude-opus-6")

    def test_versions_compare_as_numbers_with_missing_places_read_as_0(self):
        self.assertEqual(self.stand_in("feature", "normal", "claude-opus-5-11"), "claude-opus-5-10")
        self.assertEqual(self.stand_in("feature", "normal", "claude-opus-5-9-1"), "claude-opus-5-9")
        # 6.0 is the version of gpt-6-sol: neither before nor after it.
        self.assertIsNone(model_line.stand_in({("o", "n", "gpt-6-sol")}, "o", "n", "gpt-6.0-sol"))

    def test_no_stand_in(self):
        for kind, risk, asked in (
            ("feature", "normal", OPUS),  # a completed run of its own: the rule stops
            ("docs", "normal", NEXT),  # no version of the line in the cell
            ("feature", "normal", "claude-haiku-5-5"),  # another line
            ("feature", "normal", None),
            ("feature", "normal", "mystery"),
            ("feature", "normal", "other"),
        ):
            with self.subTest(asked=asked, kind=kind):
                self.assertIsNone(self.stand_in(kind, risk, asked))


class ShortNames(unittest.TestCase):
    RECORDED = frozenset({OPUS, "claude-opus-5-3", SONNET, "gpt-6.1-sol", "gpt-6-sol"})

    def read(self, written):
        return model_line.read_name(written, self.RECORDED)

    def test_case_spaces_dots_underscores_and_claude_are_ignored(self):
        for written in ("Opus 5.5", "opus-5-5", "OPUS_5_5", "claude opus 5.5", "opus5.5"):
            with self.subTest(written=written):
                self.assertEqual(self.read(written), (OPUS, False))
        self.assertEqual(self.read("GPT 6.1 Sol"), ("gpt-6.1-sol", False))
        self.assertEqual(self.read("sol 6"), ("gpt-6-sol", False))

    def test_no_version_is_the_newest_recorded_version_of_the_line(self):
        self.assertEqual(self.read("opus"), (OPUS, True))
        self.assertEqual(self.read("Claude Opus"), (OPUS, True))
        self.assertEqual(self.read("sol"), ("gpt-6.1-sol", True))

    def test_an_unrecorded_version_is_written_out_in_the_line_s_spelling(self):
        self.assertEqual(self.read("Opus 5.6"), (NEXT, False))
        self.assertEqual(self.read("sol 6.3"), ("gpt-6.3-sol", False))

    def test_what_is_not_read(self):
        for written in (OPUS, "haiku", "mystery", "opus/5.5", "", "5.5"):
            with self.subTest(written=written):
                self.assertIsNone(self.read(written))
        # A short name that fits two recorded lines is read as neither.
        self.assertIsNone(model_line.read_name("sol", {"gpt-6-sol", "gemini-2-sol"}))


class Lines(unittest.TestCase):
    """M2, M3 and M4, the table's cell and the JSON keys, from `estimate` with a reading."""

    @classmethod
    def setUpClass(cls):
        cls.model = est.fit(rows())

    def plan(self, tasks, cap=2):
        reading = model_line.read(self.model, tasks)
        return est.estimate(self.model, tasks, cap, draws=200, seed=1, reading=reading)

    def test_m2_kinds_in_plan_order_one_line_per_asked_model_and_stand_in(self):
        plan = self.plan(
            [
                task("b", "bugfix", NEXT, depends_on=("a",)),
                task("a", "feature", NEXT),
                task("c", "review", NEXT, risk="low"),
                task("d", "docs", NEXT),
                task("e", "feature", NEXT),
            ]
        )
        self.assertEqual(plan.model_lines, (M2, M2_DOCS))
        self.assertEqual(plan.warnings[:2], (M2, M2_DOCS))
        cells = {t.id: (t.cell, t.model_asked, t.model_used) for t in plan.tasks}
        self.assertEqual(cells["a"], (f"feature x normal x {OPUS}", NEXT, OPUS))
        self.assertEqual(cells["d"], ("docs x normal x claude-opus-5-3", NEXT, "claude-opus-5-3"))

    def test_the_stand_in_s_range(self):
        plan = self.plan([task("a", "feature", NEXT)])
        same = self.plan([task("a", "feature", OPUS)])
        self.assertEqual((plan.p50, plan.p80, plan.p90), (same.p50, same.p80, same.p90))
        self.assertEqual(plan.tasks[0].n, 40)

    def test_m2_the_version_after_it(self):
        plan = self.plan([task("a", "docs", "claude-opus-5-1")])
        self.assertEqual(
            plan.model_lines[0],
            "claude-opus-5-1 has no recorded run for docs. For these, this is the range of "
            "claude-opus-5-3, the version after it, not a forecast for claude-opus-5-1.",
        )

    def test_m3_with_the_medians_and_its_recorded_cells(self):
        plan = self.plan([task("x", "feature", "gpt-6.1-sol")])
        self.assertEqual(plan.model_lines, (M3,))
        self.assertEqual(plan.tasks[0].cell, "feature x normal x gpt-6.1-sol")
        self.assertEqual(plan.tasks[0].model_used, "gpt-6.1-sol")

    def test_m3_names_three_cells_at_most_and_none_without_runs(self):
        plan = self.plan([task("m", "migration", OPUS, risk="high")])
        self.assertEqual(
            plan.model_lines[0],
            "claude-opus-5-5 has no recorded run for migration, and no other version of its line "
            "has one, so this mixes models. Its recorded runs are under: feature x normal (40), "
            "review x low (40), bugfix x normal (3).",
        )
        plan = self.plan([task("a", "feature", "gpt-7-nova")])
        self.assertEqual(
            plan.model_lines[0],
            "gpt-7-nova has no recorded run for feature, and no other version of its line has "
            f"one, so this mixes models. {MEDIANS}",
        )

    def test_a_task_at_another_risk_than_its_kind_s_is_named_by_its_cell(self):
        """gpt-6.1-sol has runs in other x normal, none in other x low: M3 names the cell, not the
        kind it has runs in. A task at its kind's own risk keeps the plain kind."""
        plan = self.plan([task("o", "other", "gpt-6.1-sol", risk="low")])
        self.assertEqual(
            plan.model_lines,
            (
                "gpt-6.1-sol has no recorded run for other x low, and no other version of its "
                "line has one, so this mixes models. Its recorded runs are under: "
                "other x normal (35), review x low (4).",
            ),
        )
        model = est.fit([*rows(), *cell_rows("claude-opus-5-3", "other", "low", 3, 90, 0xA00)])
        tasks = [task("o", "other", OPUS, risk="low"), task("d", "docs", OPUS)]
        plan = est.estimate(
            model, tasks, 2, draws=200, seed=1, reading=model_line.read(model, tasks)
        )
        self.assertEqual(
            plan.model_lines,
            (
                "claude-opus-5-5 has no recorded run for other x low, docs. For these, this is "
                "the range of claude-opus-5-3, the version before it, not a forecast for "
                "claude-opus-5-5.",
            ),
        )
        self.assertEqual(plan.tasks[0].cell, "other x low x claude-opus-5-3")

    def test_m4_then_the_lines_of_the_model_it_is_read_as(self):
        plan = self.plan([task("a", "feature", "opus"), task("d", "docs", "opus")])
        self.assertEqual(plan.model_lines[0], M4)
        self.assertEqual(
            plan.model_lines[1],
            "claude-opus-5-5 has no recorded run for docs. For these, this is the range of "
            "claude-opus-5-3, the version before it, not a forecast for claude-opus-5-5.",
        )
        self.assertEqual(plan.tasks[0].model_asked, OPUS)
        self.assertEqual(plan.model_last_week, {OPUS: "2026-W10"})

    def test_one_run_of_the_asked_model_stops_the_rule(self):
        """docs holds six runs of claude-opus-5-3, an earlier version that stands in for
        claude-opus-5-5 until the cell has exactly one run of its own."""
        tasks = [task("a", "docs", OPUS)]
        self.assertEqual(model_line.read(self.model, tasks).used[0].model, "claude-opus-5-3")
        model = est.fit([*rows(), *cell_rows(OPUS, "docs", "normal", 1, 300, 0xB00)])
        self.assertEqual(model.cells[("docs", "normal", OPUS)][0], 1)
        reading = model_line.read(model, tasks)
        self.assertEqual((reading.used, reading.lines), (tuple(tasks), ()))
        plan = est.estimate(model, tasks, 2, draws=200, seed=1, reading=reading)
        self.assertEqual(plan, est.estimate(model, tasks, 2, draws=200, seed=1))
        self.assertEqual((plan.tasks[0].cell, plan.tasks[0].n), (f"docs x normal x {OPUS}", 1))

    def test_a_task_with_no_model_or_a_model_with_no_line_is_looked_up_as_before(self):
        tasks = [task("a", "feature", None), task("b", "feature", "mystery")]
        self.assertEqual(self.plan(tasks), est.estimate(self.model, tasks, 2, draws=200, seed=1))

    def test_without_a_reading_the_method_s_own_lookup(self):
        """`fit` and `locate` never fall back: the backtest scores the method's own lookup."""
        plan = est.estimate(self.model, [task("a", "feature", NEXT)], 1, draws=200)
        self.assertEqual((plan.tasks[0].cell, plan.tasks[0].n), (f"feature x normal x {NEXT}", 0))
        self.assertEqual(plan.model_lines, ())
        self.assertEqual((plan.tasks[0].model_asked, plan.tasks[0].model_used), (NEXT, NEXT))

    def test_a_method_whose_cells_do_not_reach_the_model_has_no_stand_in(self):
        tasks = [task("a", "feature", NEXT)]
        reading = model_line.read(est.fit(rows(), "kind"), tasks)
        self.assertEqual((reading.used, reading.lines), (tuple(tasks), ()))

    def test_a_reading_of_another_plan_is_refused(self):
        reading = model_line.read(self.model, [task("a", "feature", NEXT)])
        with self.assertRaises(ValueError):
            est.estimate(self.model, [task("b", "feature", NEXT)], 1, draws=200, reading=reading)


class Temp(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        patch = mock.patch.dict(os.environ, {"AGENTPACE_HOME": str(self.root / "home")})
        patch.start()
        self.addCleanup(patch.stop)
        self.data = self.root / "runs.jsonl"
        schema.write_rows(self.data, rows())

    def plan(self, document, name="plan.json"):
        path = self.root / name
        path.write_text(json.dumps(document), encoding="utf-8")
        return str(path)

    def run_cli(self, *args, data=True):
        out, err = io.StringIO(), io.StringIO()
        flags = ["--data", str(self.data)] if data else []
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main([*args, *flags, "--draws", "200"])
        self.assertEqual(code, 0, err.getvalue())
        return out.getvalue()


FEATURE = [{"id": "a", "kind": "feature"}, {"id": "b", "kind": "docs", "depends_on": ["a"]}]


class CommandLine(Temp):
    def test_estimate_prints_the_lines_under_the_total_and_first_in_warnings(self):
        out = self.run_cli(
            "estimate", self.plan({"model": "opus", "tasks": FEATURE}), "--quoted", "1 day"
        )
        lines = out.splitlines()
        docs = (
            "claude-opus-5-5 has no recorded run for docs. For these, this is the range of "
            "claude-opus-5-3, the version before it, not a forecast for claude-opus-5-5."
        )
        self.assertEqual(lines[1:3], [f"Model: {M4}", f"Model: {docs}"])
        self.assertTrue(lines[3].startswith('Quoted: "1 day"'))
        warned = lines[lines.index("Warnings:") + 1 :]
        self.assertEqual(warned[:2], [f"  - {M4}", f"  - {docs}"])
        self.assertIn("docs x normal x claude-opus-5-3 (n=6)", out)

    def test_json_has_model_asked_and_model_used_per_task(self):
        out = self.run_cli("estimate", self.plan({"model": NEXT, "tasks": FEATURE}), "--json")
        data = json.loads(out)
        self.assertEqual(
            [(t["id"], t["model_asked"], t["model_used"], t["cell"]) for t in data["tasks"]],
            [
                ("a", NEXT, OPUS, f"feature x normal x {OPUS}"),
                ("b", NEXT, "claude-opus-5-3", "docs x normal x claude-opus-5-3"),
            ],
        )
        self.assertTrue(data["warnings"][0].startswith(f"{NEXT} has no recorded run for feature."))
        plain = json.loads(self.run_cli("estimate", self.plan({"tasks": FEATURE}), "--json"))
        self.assertEqual([t["model_asked"] for t in plain["tasks"]], [None, None])
        self.assertEqual([t["model_used"] for t in plain["tasks"]], [None, None])

    def test_a_short_name_prints_what_the_full_name_prints(self):
        full = self.run_cli("estimate", self.plan({"model": OPUS, "tasks": FEATURE[:1]}))
        for written in ("Opus 5.5", "opus-5-5"):
            with self.subTest(written=written):
                short = self.plan({"model": written, "tasks": FEATURE[:1]})
                self.assertEqual(self.run_cli("estimate", short), full)

    def test_tokens_come_from_the_stand_in_s_cell(self):
        asked = self.plan({"model": NEXT, "tasks": FEATURE[:1]}, "asked.json")
        used = self.plan({"model": OPUS, "tasks": FEATURE[:1]}, "used.json")
        texts = [self.run_cli("estimate", plan, "--tokens") for plan in (asked, used)]
        tails = [text[text.index("Tokens for the plan: P50 ") :] for text in texts]
        self.assertEqual(tails[0], tails[1])
        found = [
            json.loads(self.run_cli("estimate", plan, "--tokens", "--json"))["tokens"]
            for plan in (asked, used)
        ]
        self.assertEqual(found[0], found[1])
        # Without the rule the asked model falls to its kind x risk, whose tokens are another mix.
        tasks = [task("a", "feature", NEXT)]
        plain = tokens.range_from(tokens.fit(rows()), tasks, est.DEFAULT_SEED, 200)
        self.assertNotEqual(plain.p50, found[0]["p50"])

    def test_compare_reads_each_side(self):
        # Two tasks side by side, so both caps are used (ruling for 0.20, point 3).
        pair = [FEATURE[0], {"id": "c", "kind": "feature"}]
        a = self.plan({"agent_cap": 1, "model": "opus", "tasks": pair}, "a.json")
        b = self.plan({"agent_cap": 2, "model": NEXT, "tasks": pair}, "b.json")
        out = self.run_cli("compare", a, b)
        lines = out.splitlines()
        self.assertEqual(lines[2], f"Model: {M4}")
        side_b = lines[lines.index("Plan B, the second file:") + 2]
        self.assertEqual(
            side_b,
            f"Model: {NEXT} has no recorded run for feature. For these, this is the range of "
            f"{OPUS}, the version before it, not a forecast for {NEXT}.",
        )
        # Side A's "opus" is read as claude-opus-5-5, so the sides hold different tasks.
        self.assertIn(render.TASKS_DIFFER, out)
        same = self.plan({"agent_cap": 2, "model": OPUS, "tasks": pair}, "c.json")
        self.assertNotIn(render.TASKS_DIFFER, self.run_cli("compare", a, same))
        data = json.loads(self.run_cli("compare", a, b, "--json"))
        self.assertEqual(data["a"]["warnings"][0], M4)
        self.assertEqual(data["b"]["tasks"][0]["model_used"], OPUS)

    def test_your_own_runs_are_shown_for_the_cell_that_was_used(self):
        seed = self.root / "seed"
        seed.mkdir()
        schema.write_rows(seed / "runs.jsonl", rows())
        patch = mock.patch.object(paths, "seed_dir", return_value=seed)
        patch.start()
        self.addCleanup(patch.stop)
        yours = [
            row(model=OPUS, contributor="fedcba9876543210", batch=f"m{i:011d}", duration_s=700)
            for i in range(3)
        ]
        write_store(paths.local_runs(), yours)
        out = self.run_cli("estimate", self.plan({"model": NEXT, "tasks": FEATURE[:1]}), data=False)
        self.assertIn(f"  feature x normal x {OPUS}: yours n=3, too few to show", out)


class Claims(unittest.TestCase):
    def test_the_readme_example_is_read_as_estimate_reads_it(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "plan.json"
            path.write_text(json.dumps({"model": NEXT, "tasks": FEATURE[:1]}), encoding="utf-8")
            text = claims._example_output(rows(), path)
        self.assertEqual(
            text.splitlines()[2],
            f"Model: {NEXT} has no recorded run for feature. For these, this is the range of "
            f"{OPUS}, the version before it, not a forecast for {NEXT}.",
        )


if __name__ == "__main__":
    unittest.main()
