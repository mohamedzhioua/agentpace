"""The findings of the second review of 0.20: each finding has a test that failed on
the reviewed commit. Synthetic rows only; nothing here came from a real run."""

import contextlib
import io
import json
import random
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from agentpace import claims, cli, model_line
from agentpace import estimate as est
from tests.test_nearest_version import NEXT, OPUS, Temp, cell_rows, rows, task
from tests.test_question_without_file import KINDS, brute_force

OLDER = "claude-opus-5-3"
FAMILY_NOTE = "model read as its public family for "


def asked(model, kind="feature"):
    """One task whose model is spelled as a plan spells it, as `tasks_from_json` reads it."""
    return est.tasks_from_json({"model": model, "tasks": [{"id": "a", "kind": kind}]})[0]


class ShortNameBeforeFamily(Temp):
    """Finding 1: a short name is read from its own spelling, not from its family's."""

    @classmethod
    def setUpClass(cls):
        cls.model = est.fit(rows())

    def read(self, written, kind="other"):
        reading = model_line.read(self.model, asked(written, kind))
        return reading.tasks[0].model, reading.used[0].model

    def test_a_hyphen_in_the_version_keeps_the_line(self):
        for written in ("gpt-6-1-sol", "GPT-6-1-Sol", "gpt-6_1-sol", "gpt-6 1 sol"):
            with self.subTest(written=written):
                self.assertEqual(self.read(written), ("gpt-6.1-sol", "gpt-6.1-sol"))
        self.assertEqual(self.read("gpt-6-2-sol"), ("gpt-6.2-sol", "gpt-6.1-sol"))

    def test_zero_places_at_the_end_count_as_missing(self):
        for written in ("Opus 5.6.0", "opus-5-6-0", "claude-opus-5-6-0", "Opus 5.6.0.0"):
            with self.subTest(written=written):
                self.assertEqual(self.read(written, "feature"), (NEXT, OPUS))
        self.assertEqual(self.read("gpt-6-0-sol"), ("gpt-6-sol", "gpt-6-sol"))
        self.assertEqual(self.read("sol 6.0"), ("gpt-6-sol", "gpt-6-sol"))
        # A zero inside or before the version is not one at its end.
        self.assertEqual(self.read("Opus 5.10", "feature")[0], "claude-opus-5-10")

    def test_it_prints_what_the_full_name_prints(self):
        for short, full in (("gpt-6-1-sol", "gpt-6.1-sol"), ("gpt-6-2-sol", "gpt-6.2-sol")):
            with self.subTest(short=short):
                texts = [
                    self.run_cli("estimate", "--tasks", "other", "--model", model, "--tokens")
                    for model in (short, full)
                ]
                self.assertEqual(texts[0], texts[1])
                self.assertNotIn(FAMILY_NOTE, texts[0])

    def test_a_full_name_reads_as_before(self):
        for written, family, noted in (
            ("gpt-6-sol", "gpt-6-sol", False),
            ("gpt-6.1-sol", "gpt-6.1-sol", False),
            ("claude-opus-5-5", OPUS, False),
            ("claude-opus-5-5-20261001", OPUS, True),
            ("claude-opus-5.5", OPUS, True),
            ("anthropic/claude-opus-5.5", OPUS, True),
            ("gpt-6-sol-2026-10-01", "gpt-6-sol", True),
            ("gpt-6-sol-1001", "gpt-6-sol", True),
            ("gpt-6-sol-2", "gpt-6-sol", True),  # a number after the line is no version
            ("openai/gpt-6.1-sol", "gpt-6.1-sol", True),
        ):
            with self.subTest(written=written):
                tasks = asked(written, "other")
                reading = model_line.read(self.model, tasks)
                self.assertEqual(reading.tasks[0].model, family)
                plan = est.estimate(self.model, tasks, 1, draws=100, reading=reading)
                self.assertEqual(any(n.startswith(FAMILY_NOTE) for n in plan.warnings), noted)


class TokensHaveTheirOwnStandIn(Temp):
    """Finding 2: the token range does not depend on the method of the durations."""

    def tokens(self, *args):
        out = self.run_cli("estimate", "--model", NEXT, "--tokens", "--json", *args)
        data = json.loads(out)
        found = data["tokens"]
        if found is not None:
            found.pop("stand_ins", None)  # the label; the range is what these tests compare
        return found, data.get("tokens_withheld_for")

    def test_every_method_gives_the_same_token_range(self):
        expected = self.tokens("--tasks", "feature, docs")
        self.assertIsNotNone(expected[0])
        for method in ("global", "kind", "backoff", "weighted"):
            with self.subTest(method=method):
                self.assertEqual(
                    self.tokens("--tasks", "feature, docs", "--method", method), expected
                )
        self.assertEqual(self.tokens("--tasks", "feature, docs", "--use-size"), expected)

    def part(self, data, model, method="shrunk", kind="feature"):
        args = cli.build_parser().parse_args(["estimate", "--method", method, "--draws", "200"])
        reading = model_line.read(est.fit(data, method), asked(model, kind))
        return cli._token_part(data, reading, args)

    def test_the_guard_against_mixed_counts_reads_the_stand_in(self):
        # Two harnesses under one kind: withheld only when the cell leans on both of them.
        data = [
            *rows(),
            *(
                {**r, "harness": "codex"}
                for r in cell_rows("gpt-7-nova", "feature", "normal", 5, 90, 0xB00)
            ),
        ]
        for method in ("shrunk", "kind", "global"):
            with self.subTest(method=method):
                self.assertEqual(self.part(data, NEXT, method).mixed, ())
                self.assertEqual(self.part(data, "gpt-7.1-nova", method).mixed, ("a",))

    def test_the_stand_in_comes_from_the_runs_that_recorded_tokens(self):
        # opus-5-5 has durations for feature but no token count there; opus-5-3 has both.
        data = [
            {**r, "tokens": None} if (r["model"], r["task_kind"]) == (OPUS, "feature") else r
            for r in rows()
        ]
        part, older = self.part(data, NEXT), self.part(data, OLDER)
        self.assertEqual(part.found, older.found)
        # So the text does not say that the tokens are of the durations' cells.
        self.assertEqual((part.same_cells, older.same_cells), (False, True))

    def test_a_stand_in_the_durations_do_not_name_is_named_with_the_tokens(self):
        label = "Model: the tokens for feature are the range of claude-opus-5-5, not a forecast "
        label += "for claude-opus-5-6."
        base = ["estimate", "--tasks", "feature", "--model", "claude-opus-5-6", "--tokens"]
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        data = Path(folder.name) / "rows.jsonl"
        data.write_text("".join(json.dumps(r) + "\n" for r in rows()), encoding="utf-8")
        base += ["--draws", "200", "--data", str(data)]
        for extra, told in (([], False), (["--method", "kind"], True), (["--use-size"], True)):
            with (
                self.subTest(extra=extra),
                tempfile.TemporaryDirectory() as home,
                mock.patch.dict("os.environ", {"AGENTPACE_HOME": home}),
            ):
                for as_json in (False, True):
                    out = io.StringIO()
                    with contextlib.redirect_stdout(out):
                        code = cli.main([*base, *extra, *(["--json"] if as_json else [])])
                    self.assertEqual(code, 0)
                    if not as_json:
                        self.assertEqual(label in out.getvalue().splitlines(), told)
                        continue
                    found = json.loads(out.getvalue())["tokens"].get("stand_ins")
                    expected = {
                        "cells": "feature",
                        "model_asked": "claude-opus-5-6",
                        "model_used": "claude-opus-5-5",
                    }
                    self.assertEqual(found, [expected] if told else None)


class NoModelReached(unittest.TestCase):
    """Finding 3: a lookup that stops above the model level names no model."""

    @classmethod
    def setUpClass(cls):
        cls.rows = [
            *({**r, "size": "M"} for r in rows()),
            *(
                {**r, "size": "L"}
                for r in cell_rows("claude-sonnet-5-5", "feature", "normal", 9, 80, 0xC00)
            ),
        ]
        cls.sized = est.fit(cls.rows, use_size=True)

    def plan(self, model, one):
        reading = model_line.read(model, [one])
        plan = est.estimate(model, [one], 1, draws=200, seed=1, reading=reading)
        plain = est.estimate(model, [one], 1, draws=200, seed=1)
        return plan, plain

    def test_use_size_and_no_size(self):
        plan, plain = self.plan(self.sized, task("a", "feature", NEXT))
        self.assertEqual(plan, plain)
        self.assertEqual(plan.model_lines, ())
        found = plan.tasks[0]
        self.assertEqual((found.cell, found.model_asked, found.model_used), ("feature", NEXT, None))

    def test_use_size_with_a_size_the_stand_in_ran_at(self):
        plan, _ = self.plan(self.sized, task("a", "feature", NEXT, size="M"))
        self.assertEqual(plan.tasks[0].model_used, OPUS)
        self.assertEqual(plan.tasks[0].cell, f"feature x M x normal x {OPUS}")
        self.assertEqual(len(plan.model_lines), 1)
        self.assertIn(f"this is the range of {OPUS}", plan.model_lines[0])

    def test_use_size_with_a_size_the_stand_in_never_ran_at(self):
        plan, plain = self.plan(self.sized, task("a", "feature", NEXT, size="L"))
        self.assertEqual(plan, plain)
        self.assertEqual(plan.model_lines, ())
        self.assertEqual(plan.tasks[0].cell, f"feature x L x normal x {NEXT}")
        self.assertEqual((plan.tasks[0].n, plan.tasks[0].model_used), (0, NEXT))
        # No run of the kind at this size at all: the lookup stops at the size.
        plan, plain = self.plan(self.sized, task("a", "feature", NEXT, size="XL"))
        self.assertEqual(plan, plain)
        self.assertEqual((plan.model_lines, plan.tasks[0].model_used), ((), None))

    def test_a_method_or_a_kind_that_stops_above_the_model(self):
        for method in ("global", "kind"):
            with self.subTest(method=method):
                plan, _ = self.plan(est.fit(self.rows, method), task("a", "feature", OPUS))
                self.assertEqual(plan.tasks[0].model_asked, OPUS)
                self.assertIsNone(plan.tasks[0].model_used)
        plan, _ = self.plan(est.fit(self.rows), task("m", "migration", OPUS, risk="high"))
        self.assertEqual(plan.tasks[0].cell, "migration")
        self.assertIsNone(plan.tasks[0].model_used)
        self.assertIn("so this mixes models", plan.model_lines[0])


class Refusals(Temp):
    """Findings 4 and 5: no pasted text in a refusal, and no option read in place of another."""

    def refused(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["estimate", *args])
        self.assertEqual((code, out.getvalue()), (2, ""))
        return err.getvalue()

    def test_an_entry_that_is_not_one_short_word_is_named_by_its_number(self):
        for text, number in (
            ("feature,fix confidential CLIENT_X ledger,review", 2),
            ("feature, review, fix\nledger", 3),
            ("client@example.com", 1),
            ("docs,src/CLIENT_X.py", 2),
            ("feature," + "x" * 41, 2),
            ("feature,\u4fee\u590d\u5ba2\u6237", 2),
            ("feature,,review", 2),
            ("feature,", 2),
        ):
            with self.subTest(text=text):
                self.assertEqual(
                    self.refused("--tasks", text),
                    f"agentpace: entry {number} of --tasks is not a task kind. {KINDS}\n",
                )

    def test_one_short_word_is_repeated(self):
        for word in ("bug", "Feature", "bug-fix_2", "x" * 40):
            with self.subTest(word=word):
                self.assertEqual(
                    self.refused("--tasks", f"feature, {word}"),
                    f'agentpace: "{word}" is not a task kind. {KINDS}\n',
                )

    def test_tasks_given_twice(self):
        message = "agentpace: give --tasks once, with the kinds split at commas.\n"
        for first in ("bogus", "feature", "review"):
            with self.subTest(first=first):
                self.assertEqual(self.refused("--tasks", first, "--tasks", "review"), message)
        self.assertEqual(
            self.refused("--tasks", "docs", "--tasks=docs", "--model", "a", "--model", "b"), message
        )

    def test_model_given_twice(self):
        self.assertEqual(
            self.refused("--tasks", "review", "--model", "opus", "--model", "sonnet"),
            "agentpace: give --model once.\n",
        )


def feature(task_id, *depends_on):
    return est.Task(task_id, "feature", depends_on=depends_on)


def fan_then_chain(half):
    """`half` tasks side by side, one that waits on all of them, then a chain behind it."""
    roots = [feature(f"r{i}") for i in range(half)]
    chain = [feature("c0", *(root.id for root in roots))]
    chain += [feature(f"c{i}", f"c{i - 1}") for i in range(1, half)]
    return [*roots, *chain]


class WidthIsQuick(unittest.TestCase):
    """Finding 6: the cap a plan can use, without a minute of matching."""

    def test_the_reviewed_plan_of_6400_tasks(self):
        tasks = fan_then_chain(3200)
        started = time.perf_counter()
        self.assertEqual(est.most_at_once(tasks, 5000), 3200)
        self.assertLess(time.perf_counter() - started, 2)

    def test_no_matching_when_it_cannot_change_the_cap(self):
        with mock.patch.object(est, "_matching", side_effect=AssertionError("matched")):
            tasks = fan_then_chain(5)
            for cap in (1, 2, 5):
                self.assertEqual(est.most_at_once(tasks, cap), cap)
            # The widest layer need not be the first one.
            late = [feature("a"), *(feature(f"b{i}", "a") for i in range(4)), feature("c", "b0")]
            self.assertEqual(est.most_at_once(late, 4), 4)
            self.assertEqual(est.most_at_once([feature("a"), feature("b")], 9), 2)

    def test_it_agrees_with_every_set_at_every_cap(self):
        rng = random.Random(20)
        for trial in range(400):
            count, chance = rng.randint(1, 9), rng.choice((0.1, 0.2, 0.35, 0.6))
            tasks = [
                feature(f"t{i}", *(f"t{j}" for j in range(i) if rng.random() < chance))
                for i in range(count)
            ]
            rng.shuffle(tasks)
            widest = brute_force(tasks)
            with self.subTest(trial=trial):
                self.assertEqual(est.most_at_once(tasks), widest)
                for cap in range(1, count + 2):
                    self.assertEqual(est.most_at_once(tasks, cap), min(cap, widest))


class ReadingOfOtherTasks(unittest.TestCase):
    """Finding 7: a reading is used only for the tasks it was made from."""

    def test_other_tasks_with_the_same_ids_are_refused(self):
        model = est.fit(rows())
        made = [task("a", "feature", NEXT), task("b", "feature", NEXT, depends_on=("a",))]
        reading = model_line.read(model, made)
        est.estimate(model, list(made), 1, draws=100, reading=reading)
        for other in (
            [task("a", "review", NEXT, risk="low"), made[1]],
            [task("a", "feature", OPUS), made[1]],
            [made[0], task("b", "feature", NEXT)],
            [made[0], task("b", "feature", NEXT, depends_on=("a",), size="M")],
            list(reversed(made)),
            made[:1],
        ):
            with self.subTest(other=other), self.assertRaises(ValueError) as refused:
                est.estimate(model, other, 1, draws=100, reading=reading)
            self.assertEqual(str(refused.exception), "the reading is of another plan")

    def test_another_spelling_of_one_family_is_another_task(self):
        # Both have the family gpt-6, and only the second is read as gpt-6.1-sol.
        model = est.fit(rows())
        reading = model_line.read(model, asked("openai/gpt-6", "other"))
        with self.assertRaises(ValueError):
            est.estimate(model, asked("gpt-6-1-sol", "other"), 1, draws=100, reading=reading)


class ExampleClaims(unittest.TestCase):
    """Finding 9: the example in the documents warns of unread keys as the command does."""

    def test_the_claim_counts_the_keys_that_were_not_read(self):
        document = {"agnt_cap": 4, "model": OPUS, "tasks": [{"id": "a", "kind": "feature"}]}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "plan.json"
            path.write_text(json.dumps(document), encoding="utf-8")
            texts = claims._example_outputs(rows(), path)
        for text in texts:
            self.assertIn(f"\n  - {est.unread_note(1)}\n", text)


if __name__ == "__main__":
    unittest.main()
