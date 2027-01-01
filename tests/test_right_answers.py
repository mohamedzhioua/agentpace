"""Right answers for 0.20: line M1 for a plan with no model (ruling for 0.20, point 2), the count
of keys a plan holds that were not read, the way out for refactor and migration, and task ids in
any script on a pipe that is not UTF-8. Synthetic rows only; nothing here came from a real run."""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agentpace import cli, estimate, render, schema
from tests.synthetic import row

SRC = Path(__file__).resolve().parent.parent / "src"
OPUS, SONNET, HAIKU = "claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"
MIXED = (
    "none named, so this mixes models. The median feature run took 45 s with claude-sonnet-5-5 "
    '(n=50) and 10 min with claude-opus-5-5 (n=40). Add "model" to the plan.'
)
MIXED_ALONE = 'none named, so this mixes models. Add "model" to the plan.'
KEYS = (
    "A plan has agent_cap, model and tasks; a task has id, kind, risk, size, model and depends_on."
)
WAY_OUT = "The rows record implementation work of any kind as feature"


def cell_rows(model, kind, risk, count, seconds, start):
    """`count` runs of one cell, all `seconds` long, two to a session."""
    return [
        row(
            model=model,
            task_kind=kind,
            risk=risk,
            duration_s=seconds,
            batch=f"{start + i // 2:012x}",
            offset_s=(i % 2) * seconds,
            parallel_agents=2,
        )
        for i in range(count)
    ]


def rows(sonnet=50, haiku=31):
    """feature x normal: opus 40 runs of 10 min, sonnet 45 s, haiku 31 runs of 2 h. review x low
    and docs x normal: opus only. One fable run in feature x normal."""
    return [
        *cell_rows(OPUS, "feature", "normal", 40, 600, 0x100),
        *cell_rows(SONNET, "feature", "normal", sonnet, 45, 0x200),
        *cell_rows(HAIKU, "feature", "normal", haiku, 7200, 0x300),
        *cell_rows(OPUS, "review", "low", 40, 120, 0x400),
        *cell_rows(OPUS, "docs", "normal", 40, 60, 0x500),
        *cell_rows("claude-fable-5-1", "feature", "normal", 1, 300, 0x600),
    ]


def warnings(model, tasks):
    return estimate.estimate(model, tasks, 2, draws=200, seed=1).warnings


class MixedModels(unittest.TestCase):
    """Line M1: a task with no model mixes the models of its cell, and the output says so."""

    @classmethod
    def setUpClass(cls):
        cls.model = estimate.fit(rows())

    def test_the_two_largest_models_shorter_median_first(self):
        task = estimate.Task("a", "feature")
        plan = estimate.estimate(self.model, [task], 1, draws=200)
        self.assertEqual(plan.warnings[0], MIXED)
        self.assertEqual(plan.model_lines, (MIXED,))

    def test_the_first_task_with_no_model_whose_cell_holds_two_models(self):
        tasks = [
            estimate.Task("d", "docs"),  # one model in its cell
            estimate.Task("r", "review", risk="low", model=OPUS),  # names a model
            estimate.Task("f", "feature"),
        ]
        self.assertEqual(warnings(self.model, tasks)[0], MIXED)

    def test_no_second_sentence_without_two_models_of_30_runs(self):
        tasks = [estimate.Task("d", "docs"), estimate.Task("r", "review", risk="low")]
        self.assertEqual(warnings(self.model, tasks)[0], MIXED_ALONE)
        thin = estimate.fit(rows(sonnet=29))
        # haiku's 31 runs now make the second model of the cell.
        self.assertEqual(
            warnings(thin, [estimate.Task("a", "feature")])[0],
            "none named, so this mixes models. The median feature run took 10 min with "
            "claude-opus-5-5 (n=40) and 2.0 h with claude-haiku-5-5 (n=31). "
            'Add "model" to the plan.',
        )

    def test_a_task_at_another_risk_than_its_kind_s_names_the_cell(self):
        """The medians are those of the task's kind x risk cell, so the sentence names both."""
        model = estimate.fit(
            [
                *rows(),
                *cell_rows(OPUS, "other", "low", 30, 600, 0x700),
                *cell_rows(SONNET, "other", "low", 30, 45, 0x800),
            ]
        )
        self.assertEqual(
            warnings(model, [estimate.Task("o", "other", risk="low")])[0],
            "none named, so this mixes models. The median other x low run took 45 s with "
            "claude-sonnet-5-5 (n=30) and 10 min with claude-opus-5-5 (n=30). "
            'Add "model" to the plan.',
        )

    def test_thirty_runs_are_enough(self):
        model = estimate.fit(rows(sonnet=30, haiku=29))
        first = warnings(model, [estimate.Task("a", "feature")])[0]
        self.assertIn("45 s with claude-sonnet-5-5 (n=30) and 10 min with claude-opus-5-5", first)

    def test_a_plan_where_every_task_names_a_model_has_no_model_line(self):
        tasks = [estimate.Task("a", "feature", model=OPUS), estimate.Task("b", "docs", model=OPUS)]
        plan = estimate.estimate(self.model, tasks, 2, draws=200)
        self.assertEqual(plan.model_lines, ())
        self.assertFalse(any("none named" in note for note in plan.warnings))
        self.assertNotIn("Model:", render.plan_text(plan))

    def test_one_task_with_no_model_is_enough(self):
        tasks = [estimate.Task("a", "feature", model=OPUS), estimate.Task("b", "feature")]
        self.assertEqual(warnings(self.model, tasks)[0], MIXED)

    def test_the_range_does_not_move(self):
        """The quantiles are those agentpace 0.19.3 gave for these rows and this plan."""
        tasks = [
            estimate.Task("a", "feature"),
            estimate.Task("b", "feature", depends_on=("a",)),
            estimate.Task("c", "docs", depends_on=("a",)),
            estimate.Task("r", "review", risk="low", depends_on=("b", "c")),
        ]
        expected = {
            "plan": (970.4751072364968, 1059.974365749249, 1115.6661334643359),
            "a": (387.9417134340217, 433.32240832238125, 458.3122818652021),
            "b": (387.9417134340217, 433.32240832238125, 458.3122818652021),
            "c": (63.388405687440155, 79.61567198900336, 87.88532628828145),
            "r": (122.67239481430198, 151.45956954734666, 166.8058114277667),
        }
        for boundary in (False, True):
            plan = estimate.estimate(self.model, tasks, 2, draws=400, seed=1, boundary=boundary)
            self.assertEqual(plan.warnings[0], MIXED)
            for name, found in (("plan", plan), *((t.id, t) for t in plan.tasks)):
                for q, value in zip(("p50", "p80", "p90"), expected[name], strict=True):
                    with self.subTest(boundary=boundary, name=name, q=q):
                        self.assertAlmostEqual(getattr(found, q), value, places=6)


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

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main([*args, "--data", str(self.data), "--draws", "200"])
        return code, out.getvalue(), err.getvalue()


class ModelLine(Temp):
    def test_the_model_line_is_under_the_total_and_above_the_quote(self):
        plan = self.plan({"tasks": [{"id": "a", "kind": "feature"}]})
        code, out, err = self.run_cli("estimate", plan, "--quoted", "3 weeks")
        self.assertEqual(code, 0, err)
        lines = out.splitlines()
        self.assertTrue(lines[0].startswith("Plan total on the session clock: "))
        self.assertEqual(lines[1], f"Model: {MIXED}")
        self.assertTrue(lines[2].startswith('Quoted: "3 weeks"'))
        warned = lines[lines.index("Warnings:") + 1 :]
        self.assertEqual(warned[0], f"  - {MIXED}")

    def test_json_has_the_sentence_as_its_first_warning_and_no_new_key(self):
        plan = self.plan({"tasks": [{"id": "a", "kind": "feature"}]})
        code, out, err = self.run_cli("estimate", plan, "--json")
        self.assertEqual(code, 0, err)
        data = json.loads(out)
        self.assertEqual(data["warnings"][0], MIXED)
        self.assertNotIn("model_lines", data)

    def test_compare_prints_it_on_each_side_with_no_model(self):
        a = self.plan({"tasks": [{"id": "a", "kind": "feature"}]}, "a.json")
        b = self.plan({"model": OPUS, "tasks": [{"id": "a", "kind": "feature"}]}, "b.json")
        code, out, err = self.run_cli("compare", a, b)
        self.assertEqual(code, 0, err)
        self.assertEqual(out.count(f"Model: {MIXED}"), 1)
        self.assertEqual(out.splitlines()[2], f"Model: {MIXED}")
        code, out, err = self.run_cli("compare", a, b, "--json")
        self.assertEqual(code, 0, err)
        data = json.loads(out)
        self.assertEqual(data["a"]["warnings"][0], MIXED)
        self.assertNotIn(MIXED, data["b"]["warnings"])


# Five keys not read: agents, CANARY_PLAN_KEY, models, dependsOn and blocked_by.
DOCUMENT = {
    "$schema": "x",
    "name": "n",
    "title": "t",
    "description": "d",
    "notes": "n",
    "_comment": "c",
    "agents": 3,
    "CANARY_PLAN_KEY": 1,
    "model": OPUS,
    "tasks": [
        {"id": "a", "kind": "feature", "notes": "x", "_why": "y", "models": ["z"]},
        {"id": "b", "kind": "docs", "dependsOn": ["a"], "blocked_by": ["a"]},
    ],
}


class UnreadKeys(Temp):
    def test_only_unknown_keys_are_counted(self):
        estimate.tasks_from_json(DOCUMENT)
        self.assertEqual(estimate.unread_keys(DOCUMENT), 5)
        self.assertEqual(estimate.unread_keys({"tasks": [{"id": "a", "kind": "feature"}]}), 0)

    def test_the_warning_by_count(self):
        self.assertEqual(estimate.unread_note(4), f"4 keys in this plan were not read. {KEYS}")
        self.assertEqual(estimate.unread_note(1), f"1 key in this plan was not read. {KEYS}")

    def test_estimate_warns_in_text_and_json_without_the_keys(self):
        plan = self.plan(DOCUMENT)
        code, out, err = self.run_cli("estimate", plan)
        self.assertEqual(code, 0, err)
        self.assertIn(f"  - 5 keys in this plan were not read. {KEYS}", out)
        for key in ("CANARY_PLAN_KEY", "dependsOn", "blocked_by", "agents", "models"):
            self.assertNotIn(key, out + err)
        code, out, err = self.run_cli("estimate", plan, "--json")
        self.assertEqual(code, 0, err)
        self.assertEqual(
            json.loads(out)["warnings"][0], f"5 keys in this plan were not read. {KEYS}"
        )

    def test_it_follows_the_model_line(self):
        document = {"agents": 2, "tasks": [{"id": "a", "kind": "feature"}]}
        code, out, err = self.run_cli("estimate", self.plan(document), "--json")
        self.assertEqual(code, 0, err)
        self.assertEqual(
            json.loads(out)["warnings"][:2], [MIXED, f"1 key in this plan was not read. {KEYS}"]
        )

    def test_a_plan_with_no_unknown_key_has_no_warning(self):
        document = {**DOCUMENT, "tasks": [{"id": "a", "kind": "feature"}]}
        for key in ("agents", "CANARY_PLAN_KEY"):
            del document[key]
        code, out, err = self.run_cli("estimate", self.plan(document), "--json")
        self.assertEqual(code, 0, err)
        self.assertFalse(any("not read" in note for note in json.loads(out)["warnings"]))

    def test_compare_counts_each_side(self):
        a = self.plan(DOCUMENT, "a.json")
        b = self.plan({"model": OPUS, "x": 1, "tasks": [{"id": "a", "kind": "feature"}]}, "b.json")
        code, out, err = self.run_cli("compare", a, b, "--json")
        self.assertEqual(code, 0, err)
        data = json.loads(out)
        self.assertEqual(data["a"]["warnings"][0], f"5 keys in this plan were not read. {KEYS}")
        self.assertEqual(data["b"]["warnings"][0], f"1 key in this plan was not read. {KEYS}")
        code, out, err = self.run_cli("compare", a, b)
        self.assertEqual(code, 0, err)
        self.assertIn(f"  - 5 keys in this plan were not read. {KEYS}", out)
        self.assertIn(f"  - 1 key in this plan was not read. {KEYS}", out)
        self.assertNotIn("CANARY_PLAN_KEY", out + err)


class FeatureWayOut(unittest.TestCase):
    """A refactor or migration task with no run in its kind is told where such runs went."""

    @classmethod
    def setUpClass(cls):
        cls.model = estimate.fit(rows())

    def cell_note(self, task):
        return next(note for note in warnings(self.model, [task]) if note.startswith("cell "))

    def test_with_a_model_that_has_feature_runs(self):
        note = self.cell_note(estimate.Task("a", "refactor", model=OPUS))
        self.assertTrue(
            note.endswith(
                "The rows record implementation work of any kind as feature; for "
                "claude-opus-5-5 that is 40 runs. Give the task kind feature to use them."
            ),
            note,
        )

    def test_tasks_that_share_the_note_each_get_their_model_s_count(self):
        tasks = [
            estimate.Task("a", "refactor", model=OPUS),
            estimate.Task("b", "refactor", model=SONNET),
            estimate.Task("c", "refactor", model=OPUS),
            estimate.Task("d", "refactor"),
        ]
        notes = [note for note in warnings(self.model, tasks) if note.startswith("cell ")]
        self.assertEqual(len(notes), 1)
        self.assertTrue(
            notes[0].endswith(
                "as feature; for claude-opus-5-5 that is 40 runs and for claude-sonnet-5-5 that "
                "is 50 runs. Give the task kind feature to use them."
            ),
            notes[0],
        )

    def test_one_run(self):
        note = self.cell_note(estimate.Task("a", "migration", model="claude-fable-5-1"))
        self.assertIn("; for claude-fable-5-1 that is 1 run. Give", note)

    def test_without_a_model_or_without_runs_the_model_part_is_left_out(self):
        for task in (
            estimate.Task("a", "migration", risk="high"),
            estimate.Task("a", "refactor", model="gpt-x"),
        ):
            with self.subTest(task=task):
                self.assertTrue(
                    self.cell_note(task).endswith(
                        "(40). The rows record implementation work of any kind as feature. "
                        "Give the task kind feature to use them."
                    )
                )

    def test_only_for_refactor_and_migration_with_no_run_in_their_kind(self):
        self.assertNotIn(WAY_OUT, self.cell_note(estimate.Task("a", "bugfix", model=OPUS)))
        recorded = estimate.fit([*rows(), *cell_rows(OPUS, "refactor", "normal", 3, 900, 0x700)])
        cells = warnings(recorded, [estimate.Task("a", "refactor", model=OPUS)])
        self.assertTrue(cells)
        self.assertFalse(any(WAY_OUT in note for note in cells))


class AnyScript(unittest.TestCase):
    """A pipe on Windows gets cp1252. A task id it cannot write is escaped, never a crash."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.data = self.root / "runs.jsonl"
        schema.write_rows(self.data, rows())
        self.env = {
            **os.environ,
            "PYTHONPATH": str(SRC),
            "AGENTPACE_HOME": str(self.root / "home"),
            "PYTHONIOENCODING": "cp1252",
        }
        self.flags = ("--data", str(self.data), "--draws", "200")

    def estimate(self, tasks):
        plan = self.root / "plan.json"
        plan.write_text(json.dumps({"model": OPUS, "tasks": tasks}), encoding="utf-8")
        return subprocess.run(
            [sys.executable, "-m", "agentpace", "estimate", str(plan), *self.flags],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            env=self.env,
            timeout=120,
            check=False,
        )

    def test_a_task_id_in_chinese_with_an_arrow_prints_escaped(self):
        done = self.estimate([{"id": "数据→库", "kind": "feature"}])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(b"\\u6570\\u636e\\u2192\\u5e93", done.stdout)
        self.assertIn(b"Critical path: \\u6570\\u636e\\u2192\\u5e93 (longest", done.stdout)

    def test_a_refusal_that_names_such_an_id_prints_escaped(self):
        # Python escapes on stderr by default; this keeps it so after the streams are reconfigured.
        done = self.estimate([{"id": "a", "kind": "feature", "depends_on": ["数据→"]}])
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertEqual(
            done.stderr.strip(),
            b"agentpace: task 'a' depends on unknown task '\\u6570\\u636e\\u2192'",
        )


if __name__ == "__main__":
    unittest.main()
