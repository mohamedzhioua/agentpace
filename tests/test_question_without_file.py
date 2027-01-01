"""Ruling for 0.20, points 3 to 5: the cap a plan can use and a plan of one task, `--short`, and
the question without a file, `--tasks`. Synthetic rows only; nothing here came from a real run."""

import contextlib
import io
import itertools
import json
import os
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agentpace import claims, cli, paths, render, schema
from agentpace import estimate as est
from tests.synthetic import dataset

REPO = Path(__file__).resolve().parent.parent
OPUS = "claude-opus-5-5"
DRAWS = ("--draws", "300")
# The shape of the shipped example: five tasks, at most two of them at once.
EXAMPLE = [
    {"id": "schema", "kind": "feature"},
    {"id": "api", "kind": "feature", "depends_on": ["schema"]},
    {"id": "ui", "kind": "feature", "depends_on": ["schema"]},
    {"id": "docs", "kind": "docs", "depends_on": ["api"]},
    {"id": "review", "kind": "review", "depends_on": ["api", "ui"]},
]
REDUCED = (
    "Effective parallelism at cap 2 (agent_cap is 3, but this plan can run at most 2 tasks at "
    "once): "
)
TASKS_LINE = "Tasks from --tasks run one after another. For tasks side by side, write a plan file."
SHORT_LINE = (
    "Short form. Left out: the task table, effective parallelism, the method and the runs that "
    "did not complete. Run it without --short to see them."
)
KINDS = "Kinds: feature, bugfix, refactor, migration, tests, docs, review, other."


def gapped():
    """The synthetic rows with a gap after every run, so sessions ran below one agent at a time
    and the throughput term can lengthen a total."""
    return [{**row, "offset_s": row["offset_s"] * 3} for row in dataset()]


def tasks_of(document):
    return est.tasks_from_json({"agent_cap": 1, "tasks": document})[0]


def brute_force(tasks):
    """The largest set of tasks in which none waits on another, by trying every set."""
    below = {task.id: set(task.depends_on) for task in tasks}
    changed = True
    while changed:  # the transitive closure
        changed = False
        for task_id, found in below.items():
            wider = found.union(*(below[other] for other in found))
            if wider != found:
                below[task_id], changed = wider, True
    for size in range(len(tasks), 0, -1):
        for chosen in itertools.combinations([task.id for task in tasks], size):
            if all(a not in below[b] for a in chosen for b in chosen):
                return size
    return 0


class MostAtOnce(unittest.TestCase):
    def test_small_plans(self):
        chain = [{"id": "a", "kind": "feature"}, {"id": "b", "kind": "docs", "depends_on": ["a"]}]
        cases = {
            "the example": (EXAMPLE, 2),
            "a chain": (chain, 1),
            "one task": (chain[:1], 1),
            "side by side": ([{"id": str(i), "kind": "feature"} for i in range(4)], 4),
            # `c` waits on `a` through `b`, so `a` and `c` never run at once.
            "through others": (
                [
                    {"id": "a", "kind": "feature"},
                    {"id": "b", "kind": "feature", "depends_on": ["a", "a"]},
                    {"id": "c", "kind": "feature", "depends_on": ["b"]},
                    {"id": "d", "kind": "feature", "depends_on": ["a"]},
                ],
                2,
            ),
        }
        for name, (document, expected) in cases.items():
            with self.subTest(plan=name):
                self.assertEqual(est.most_at_once(tasks_of(document)), expected)

    def test_it_agrees_with_every_set_on_random_plans(self):
        rng = random.Random(3)
        for trial in range(300):
            count = rng.randint(1, 8)
            document = [
                {
                    "id": f"t{i}",
                    "kind": "feature",
                    "depends_on": [f"t{j}" for j in range(i) if rng.random() < 0.3],
                }
                for i in range(count)
            ]
            tasks = tasks_of(document)
            with self.subTest(trial=trial):
                self.assertEqual(est.most_at_once(tasks), brute_force(tasks))

    def test_a_long_plan_is_quick(self):
        # Two chains of 400: a matching of 798 pairs, far below a second.
        document = [{"id": "a0", "kind": "feature"}, {"id": "b0", "kind": "feature"}]
        for i in range(1, 400):
            document += [
                {"id": f"a{i}", "kind": "feature", "depends_on": [f"a{i - 1}"]},
                {"id": f"b{i}", "kind": "feature", "depends_on": [f"b{i - 1}"]},
            ]
        self.assertEqual(est.most_at_once(tasks_of(document)), 2)


class PlanBoundary(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = est.fit(gapped())

    def plan(self, document, cap, boundary=True):
        tasks = est.tasks_from_json({"agent_cap": cap, "model": OPUS, "tasks": document})[0]
        return est.estimate(self.model, tasks, cap, draws=400, boundary=boundary)

    def test_a_cap_above_the_plan_is_read_as_what_the_plan_can_use(self):
        above, at = self.plan(EXAMPLE, 3), self.plan(EXAMPLE, 2, boundary=False)
        self.assertEqual((above.agent_cap, above.agent_cap_used), (3, 2))
        # The same draws at the cap used: only the cap the plan gave differs.
        self.assertEqual((above.p50, above.p80, above.p90), (at.p50, at.p80, at.p90))
        self.assertEqual(above.tasks, at.tasks)
        self.assertEqual(above.effective_parallelism, at.effective_parallelism)
        line = render.parallelism_text(above)
        self.assertTrue(line.startswith(REDUCED), line)
        self.assertEqual(line[len(REDUCED) :], render.parallelism_text(at).split(": ", 1)[1])

    def test_without_the_boundary_the_cap_is_as_given(self):
        given = self.plan(EXAMPLE, 3, boundary=False)
        self.assertIsNone(given.agent_cap_used)
        self.assertNotEqual(given.p90, self.plan(EXAMPLE, 3).p90)
        self.assertTrue(
            render.parallelism_text(given).startswith("Effective parallelism at cap 3: ")
        )

    def test_a_cap_the_plan_can_use_prints_as_before(self):
        used = self.plan(EXAMPLE, 2)
        self.assertEqual(used.agent_cap_used, 2)
        self.assertEqual(
            render.plan_text(used), render.plan_text(self.plan(EXAMPLE, 2, boundary=False))
        )

    def test_a_chain_says_one_task(self):
        chain = [{"id": "a", "kind": "feature"}, {"id": "b", "kind": "docs", "depends_on": ["a"]}]
        line = render.parallelism_text(self.plan(chain, 4))
        self.assertTrue(
            line.startswith(
                "Effective parallelism at cap 1 (agent_cap is 4, but this plan can run at most "
                "1 task at once): "
            ),
            line,
        )

    def test_a_plan_of_one_task_totals_its_task_row(self):
        one = [{"id": "api", "kind": "feature"}]
        plan = self.plan(one, 3)
        row = plan.tasks[0]
        self.assertEqual((plan.p50, plan.p80, plan.p90), (row.p50, row.p80, row.p90))
        self.assertEqual(plan.throughput_bound_share, 0.0)
        # Without the rule, sessions that ran below one agent at a time lengthen one run's total.
        before = self.plan(one, 1, boundary=False)
        self.assertGreater(before.p50, 2 * before.tasks[0].p50)
        self.assertEqual(plan.tasks, before.tasks)
        text = render.plan_text(plan)
        self.assertIn(f"\n{render.ONE_TASK}\nMethod: ", text)
        self.assertNotIn("Effective parallelism", text)
        self.assertEqual(render.ONE_TASK, "One task, so the plan total is its task row.")

    def test_the_json_gives_the_cap_used_beside_the_cap(self):
        keys = list(render.plan_dict(self.plan(EXAMPLE, 3)))
        self.assertEqual(keys[keys.index("agent_cap") + 1], "agent_cap_used")
        self.assertEqual(render.plan_dict(self.plan(EXAMPLE, 3))["agent_cap_used"], 2)


class Temp(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        patch = mock.patch.dict(os.environ, {"AGENTPACE_HOME": str(self.root / "home")})
        patch.start()
        self.addCleanup(patch.stop)
        self.data = self.root / "rows.jsonl"
        schema.write_rows(self.data, gapped())

    def write(self, document, name="plan.json"):
        path = self.root / name
        path.write_text(json.dumps(document), encoding="utf-8")
        return str(path)

    def run_cli(self, *args, data=True):
        out, err = io.StringIO(), io.StringIO()
        extra = ("--data", str(self.data), *DRAWS) if data else DRAWS
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main([*args, *extra])
        return code, out.getvalue(), err.getvalue()

    def output(self, *args):
        code, out, err = self.run_cli(*args)
        self.assertEqual(code, 0, err)
        return out


class CapOnTheCommandLine(Temp):
    def test_estimate_and_its_json(self):
        plan = self.write({"agent_cap": 3, "model": OPUS, "tasks": EXAMPLE})
        self.assertIn(f"\n{REDUCED}", self.output("estimate", plan))
        shown = json.loads(self.output("estimate", plan, "--json"))
        self.assertEqual((shown["agent_cap"], shown["agent_cap_used"]), (3, 2))

    def test_compare_reads_the_caps_used(self):
        a = self.write({"agent_cap": 2, "model": OPUS, "tasks": EXAMPLE}, "a.json")
        b = self.write({"agent_cap": 3, "model": OPUS, "tasks": EXAMPLE}, "b.json")
        out = self.output("compare", a, b)
        table = out[out.index("Plan totals on the session clock, side by side:") :]
        for line in table.splitlines()[2:5]:
            self.assertTrue(line.endswith("  0 s"), line)
        # Both totals come from cap 2, so no sentence says what a gap between caps rests on.
        for sentence in (render.DIFFERENT_SESSIONS, render.SAME_SESSIONS, render.TASKS_DIFFER):
            self.assertNotIn(sentence, table)
        self.assertEqual(table.splitlines()[-1], render.SCENARIO_NOTE)

    def test_compare_names_the_cap_each_side_s_parallelism_was_learned_at(self):
        """Side A's figure and sessions are cap 2's: the line says so, beside its agent_cap 3."""
        a = self.write({"agent_cap": 3, "model": OPUS, "tasks": EXAMPLE}, "a.json")
        b = self.write({"agent_cap": 2, "model": OPUS, "tasks": EXAMPLE}, "b.json")
        lines = self.output("compare", a, b).splitlines()
        side_a, side_b = (line for line in lines if line.startswith("agent_cap ") and ":" in line)
        self.assertTrue(side_a.startswith("agent_cap 3, cap 2 used: effective parallelism "))
        self.assertTrue(side_b.startswith("agent_cap 2: effective parallelism "))
        self.assertEqual(side_a.split(": ", 1)[1], side_b.split(": ", 1)[1])

    def test_compare_of_a_plan_of_one_task_prints_no_parallelism_figure(self):
        a = self.write({"agent_cap": 3, "model": OPUS, "tasks": EXAMPLE[:1]}, "a.json")
        b = self.write({"agent_cap": 2, "model": OPUS, "tasks": EXAMPLE}, "b.json")
        lines = self.output("compare", a, b).splitlines()
        self.assertIn(f"agent_cap 3: {render.ONE_TASK}", lines)
        self.assertFalse(any(line.startswith("agent_cap 3: effective") for line in lines))


def without_the_four(full, tasks):
    """The full text without the task table, the parallelism line, the method and the runs that
    did not complete: what `--short` leaves out."""
    lines = full.rstrip("\n").split("\n")
    header = next(i for i, line in enumerate(lines) if line.startswith("task  "))
    del lines[header : header + tasks + 2]
    dropped = ("Effective parallelism at ", render.ONE_TASK, "Method: ", "Not completed, by ")
    return [line for line in lines if not line.startswith(dropped)]


class Short(Temp):
    def test_it_leaves_out_four_things_and_says_so_last(self):
        for name, tasks in (("five", EXAMPLE), ("one", EXAMPLE[:1])):
            with self.subTest(plan=name):
                plan = self.write({"agent_cap": 3, "model": OPUS, "tasks": tasks})
                full = self.output("estimate", plan, "--quoted", "3 weeks")
                short = self.output("estimate", plan, "--quoted", "3 weeks", "--short")
                expected = [*without_the_four(full, len(tasks)), SHORT_LINE]
                self.assertEqual(short, "\n".join(expected) + "\n")
                self.assertIn("\nCritical path: ", short)
                self.assertIn("\nRows: ", short)

    def test_the_short_line_comes_after_the_tokens(self):
        plan = self.write({"agent_cap": 3, "model": OPUS, "tasks": EXAMPLE})
        full = self.output("estimate", plan, "--tokens")
        short = self.output("estimate", plan, "--tokens", "--short")
        self.assertEqual(short.splitlines()[-1], SHORT_LINE)
        tokens = full[full.index("\n\nTokens for the plan") :]
        self.assertTrue(short.endswith(tokens + SHORT_LINE + "\n"))

    def test_json_ignores_it(self):
        plan = self.write({"agent_cap": 3, "model": OPUS, "tasks": EXAMPLE})
        self.assertEqual(
            self.output("estimate", plan, "--json", "--short"),
            self.output("estimate", plan, "--json"),
        )


class Tasks(Temp):
    def file_plan(self, model=None):
        document = {
            "agent_cap": 1,
            "tasks": [
                {"id": "feature", "kind": "feature"},
                {"id": "feature-2", "kind": "feature", "depends_on": ["feature"]},
                {"id": "review", "kind": "review", "depends_on": ["feature-2"]},
            ],
        }
        if model is not None:
            document["model"] = model
        return self.write(document)

    def test_the_plan_it_stands_for(self):
        document = cli._tasks_plan(" feature,feature , review,feature ", "opus")
        self.assertEqual(
            document,
            {
                "agent_cap": 1,
                "model": "opus",
                "tasks": [
                    {"id": "feature", "kind": "feature"},
                    {"id": "feature-2", "kind": "feature", "depends_on": ["feature"]},
                    {"id": "review", "kind": "review", "depends_on": ["feature-2"]},
                    {"id": "feature-3", "kind": "feature", "depends_on": ["review"]},
                ],
            },
        )
        self.assertNotIn("model", cli._tasks_plan("docs", None))

    def test_byte_equal_to_the_file_plus_one_line(self):
        for model in ("opus", OPUS, "Opus 5.5"):
            with self.subTest(model=model):
                asked = self.output(
                    "estimate", "--tasks", "feature, feature, review", "--model", model
                )
                from_file = self.output("estimate", self.file_plan(model))
                self.assertEqual(asked, from_file + TASKS_LINE + "\n")
        # A short name goes through the plan's reading: with its version, it is the family.
        self.assertEqual(
            self.output("estimate", "--tasks", "feature", "--model", "opus-5-5"),
            self.output("estimate", "--tasks", "feature", "--model", OPUS),
        )

    def test_with_no_model_line_m1_asks_for_the_flag(self):
        asked = self.output("estimate", "--tasks", "feature, feature, review")
        from_file = self.output("estimate", self.file_plan())
        self.assertIn('Add "model" to the plan.', from_file)
        self.assertNotIn('Add "model" to the plan.', asked)
        self.assertIn("none named, so this mixes models.", asked)
        self.assertEqual(
            asked, from_file.replace('Add "model" to the plan.', "Add --model.") + TASKS_LINE + "\n"
        )

    def test_json_is_the_file_plan_s(self):
        asked = self.output(
            "estimate", "--tasks", "feature, feature, review", "--model", "opus", "--json"
        )
        self.assertEqual(asked, self.output("estimate", self.file_plan("opus"), "--json"))

    def test_with_short_the_tasks_line_comes_first(self):
        out = self.output("estimate", "--tasks", "feature, review", "--model", OPUS, "--short")
        self.assertEqual(out.splitlines()[-2:], [TASKS_LINE, SHORT_LINE])

    def test_refusals(self):
        plan = self.file_plan(OPUS)
        cases = [
            (("--tasks", "feature, bug"), f'"bug" is not a task kind. {KINDS}'),
            (
                ("--tasks", "feature,,review"),
                f"entry 2 of --tasks is not a task kind. {KINDS}",
            ),
            (("--tasks", "Feature"), f'"Feature" is not a task kind. {KINDS}'),
            ((), "give one of a plan file, --example or --tasks."),
            ((plan, "--example"), "give one of a plan file, --example or --tasks."),
            ((plan, "--tasks", "feature"), "give one of a plan file, --example or --tasks."),
            (("--example", "--tasks", "feature"), "give one of a plan file, --example or --tasks."),
            (
                (plan, "--model", "opus"),
                '--model goes with --tasks. In a plan file, write "model".',
            ),
            (
                ("--example", "--model", "opus"),
                '--model goes with --tasks. In a plan file, write "model".',
            ),
        ]
        for args, message in cases:
            with self.subTest(args=args):
                code, out, err = self.run_cli("estimate", *args)
                self.assertEqual((code, out, err), (2, "", f"agentpace: {message}\n"))


class Documents(unittest.TestCase):
    """The README's first command is `--example --short`; the full example is in docs/cli.md."""

    def test_the_readme_runs_the_short_example(self):
        readme = (REPO / "README.md").read_text(encoding="utf-8")
        self.assertIn("```bash\nuvx agentpace estimate --example --short\n```", readme)
        self.assertIn("<!-- claim:example_output_short -->", readme)
        self.assertNotIn("<!-- claim:example_output -->", readme)
        cli_doc = (REPO / "docs" / "cli.md").read_text(encoding="utf-8")
        self.assertIn("<!-- claim:example_output -->", cli_doc)
        workflow = (REPO / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        self.assertIn("agentpace estimate --example --short >", workflow)
        self.assertIn("claim:example_output_short", workflow)

    def test_no_marker_shows_inside_a_box(self):
        """A claim's marker is a comment: outside a fence nobody sees it, inside one everybody."""
        for path in [REPO / "README.md", *sorted((REPO / "docs").glob("*.md"))]:
            fenced = False
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if line.lstrip().startswith("```"):
                    fenced = not fenced
                elif fenced and "claim:" in line:
                    self.assertFalse(line.startswith("<!--"), f"{path.name}:{number}")

    def test_the_release_check_follows_ci(self):
        """docs/releasing.md runs the short example and compares it with the README's own claim,
        as CI does: its one-liner, run as written, passes on what the command prints."""
        steps = (REPO / "docs" / "releasing.md").read_text(encoding="utf-8")
        self.assertIn('agentpace" estimate --example --short > example.txt', steps)
        check = next(
            line
            for line in steps.splitlines()
            if line.startswith("python -I -c ") and "claim:" in line
        )
        script = check[len('python -I -c "') : check.rindex('" README.md example.txt')]
        out = io.StringIO()
        with (
            tempfile.TemporaryDirectory() as home,
            mock.patch.dict(os.environ, {"AGENTPACE_HOME": home}),
            contextlib.redirect_stdout(out),
        ):
            self.assertEqual(cli.main(["estimate", "--example", "--short"]), 0)
            example = Path(home) / "example.txt"
            example.write_text(out.getvalue(), encoding="utf-8")
            done = subprocess.run(
                [sys.executable, "-I", "-c", script, str(REPO / "README.md"), str(example)],
                capture_output=True,
                text=True,
            )
        self.assertEqual((done.returncode, done.stderr), (0, ""))

    def test_claims_checks_the_command_reference(self):
        default = cli.build_parser().parse_args(["claims"]).files
        self.assertIn("docs/cli.md", default)

    def test_the_short_claim_is_what_the_command_prints(self):
        out = io.StringIO()
        with (
            tempfile.TemporaryDirectory() as home,
            mock.patch.dict(os.environ, {"AGENTPACE_HOME": home}),
            contextlib.redirect_stdout(out),
        ):
            self.assertEqual(cli.main(["estimate", "--example", "--short"]), 0)
        rows = schema.read_dataset([paths.seed_dir()])
        full, short = claims._example_outputs(rows, REPO / "examples" / "plan.json")
        self.assertEqual(short, "\n" + out.getvalue())
        self.assertTrue(full.startswith(short.split("\n\n")[0]))


if __name__ == "__main__":
    unittest.main()
