"""The nearest recorded version of a model's line, at the plan boundary (ruling for 0.20, point 1).

A task whose kind x risk x model cell holds no completed run is looked up under the nearest earlier
recorded version of the same line with a completed run in that kind x risk, else the nearest later
one. Line, version and stand-in follow `model-line-v1`, registered and frozen in
`experiments/model_line/PROTOCOL.md`, section "Definition". Only `estimate` and `compare` apply it,
with a label. `fit`, `locate` and the backtest never see it, so the backtest goes on scoring the
method's own lookup.

Short names are read here too, against the models the rows record, never in
`ingest.normalize_model`: `Opus 5.5` and `opus-5-5` are `claude-opus-5-5`, and `opus` with no
version is the newest recorded version of its line.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace

from agentpace import ingest
from agentpace.estimate import Model, Task, cell_name, model_cell, two_models

Version = tuple[int, ...]

_NUMBER = re.compile(r"\d+(?:\.\d+)*")
# A short name: letters and digits, with spaces, dots, underscores or hyphens between them.
_SHORT = re.compile(r"[a-z0-9 ._-]+")
_TOKEN = re.compile(r"[a-z]+|\d+")
# A spelling whose numbers stand together, each of one or two digits: a version, and no date or
# build number, as `claude-opus-5-5-20261001` and `gpt-6-sol-2026-10-01` have.
_VERSION_ONLY = re.compile(r"[^0-9]+(?:0|[1-9][0-9]?)(?:[ ._-]+(?:0|[1-9][0-9]?))*[^0-9]*")


def parse(name: str) -> tuple[str, Version] | None:
    """A family's line and version, by the registered definition: split at hyphens, the numbers in
    order are the version, the words in order the line. None for a family with no number."""
    words: list[str] = []
    numbers: list[int] = []
    for part in name.split("-"):
        if _NUMBER.fullmatch(part):
            numbers += [int(place) for place in part.split(".")]
        else:
            words.append(part)
    if not numbers or not words:
        return None
    return "-".join(words), tuple(numbers)


def _padded(version: Version, width: int) -> Version:
    """Missing places read as 0, so versions of different lengths compare as numbers."""
    return version + (0,) * (width - len(version))


def _earlier(a: Version, b: Version) -> bool:
    width = max(len(a), len(b))
    return _padded(a, width) < _padded(b, width)


def _same(a: Version, b: Version) -> bool:
    width = max(len(a), len(b))
    return _padded(a, width) == _padded(b, width)


def stand_in(
    cells: Collection[tuple[str, str, str]], kind: str, risk: str, asked: str | None
) -> str | None:
    """The model a task is looked up under instead of `asked`, or None when there is none.

    `cells` holds a (kind, risk, model) key for each cell with a completed run with a duration,
    as `Model.cells` does. With one such run of `asked` in the cell there is no stand-in."""
    if asked is None or (kind, risk, asked) in cells:
        return None
    parsed = parse(asked)
    if parsed is None:
        return None
    line, version = parsed
    same: list[tuple[Version, str]] = []
    for cell_kind, cell_risk, name in cells:
        other = parse(name) if (cell_kind, cell_risk) == (kind, risk) else None
        if other is not None and other[0] == line:
            same.append((other[1], name))
    width = max([len(version), *(len(found) for found, _ in same)])
    below = sorted((_padded(v, width), name) for v, name in same if _earlier(v, version))
    if below:
        return below[-1][1]
    above = sorted((_padded(v, width), name) for v, name in same if _earlier(version, v))
    return above[0][1] if above else None


def _build(template: str, line: str, version: Version) -> str | None:
    """A family of `line` at `version`, spelled as `template`, another family of the line, is:
    the version where its numbers were. None when no spelling is a family as ingest stores it."""
    parts = template.split("-")
    at = [index for index, part in enumerate(parts) if _NUMBER.fullmatch(part)]
    before, after = parts[: at[0]], [p for i, p in enumerate(parts) if i > at[0] and i not in at]
    for joiner in ("-", "."):
        built = "-".join([*before, joiner.join(str(place) for place in version), *after])
        if ingest.normalize_model(built) == built and parse(built) == (line, version):
            return built
    return None


def read_name(written: str, recorded: Collection[str]) -> tuple[str, bool] | None:
    """The family a short name stands for, and whether the name gave no version, in which case it
    is the newest recorded version of its line. Case, spaces, dots, underscores and hyphens are
    ignored, and the line's first word, such as `claude-`, may be left out. None when the name is
    recorded as written, or reads as no recorded line, or as more than one."""
    lowered = written.lower()
    if written in recorded or not _SHORT.fullmatch(lowered):
        return None
    tokens = _TOKEN.findall(lowered)
    words = [token for token in tokens if not token.isdigit()]
    version = tuple(int(token) for token in tokens if token.isdigit())
    while len(version) > 1 and version[-1] == 0:  # 5.6.0 is 5.6: a missing place reads as 0
        version = version[:-1]
    lines: dict[str, list[tuple[Version, str]]] = {}
    for name in sorted(recorded):
        parsed = parse(name)
        if parsed is not None:
            lines.setdefault(parsed[0], []).append((parsed[1], name))
    matches = [line for line in lines if words and words in (line.split("-"), line.split("-")[1:])]
    if len(matches) != 1:
        return None
    line = matches[0]
    width = max(len(found) for found, _ in lines[line])
    newest = max(lines[line], key=lambda item: (_padded(item[0], width), item[1]))[1]
    if not version:
        return newest, True
    equal = [name for found, name in lines[line] if _same(found, version)]
    if equal:
        return equal[0], False
    built = _build(newest, line, version)
    return None if built is None else (built, False)


def _asked(task: Task, recorded: Collection[str]) -> tuple[Task, bool]:
    """The task with a short name written out, and whether the name gave no version. The name is
    read as the plan spells it, before its public family: the family of `gpt-6-2-sol` is `gpt-6`,
    which is another line. A dated or longer name is read by its family, as before."""
    written = task.model_written
    if task.model_as_family and written is not None and _VERSION_ONLY.fullmatch(written.lower()):
        found = read_name(written, recorded)
        if found is not None and found[0] != task.model:
            return replace(task, model=found[0], model_as_family=False, model_written=None), False
    found = None if task.model is None else read_name(task.model, recorded)
    if found is None:
        return replace(task, model_written=None), False
    return replace(task, model=found[0], model_written=None), found[1]


@dataclass(frozen=True)
class Reading:
    """A plan's tasks as the plan boundary reads them. `source` are the tasks it was made from, as
    given; `tasks` have short names written out; `used` are the same tasks with the model each is
    looked up under; `lines` are the sentences that say so, in plan order, for the `Model:` line
    and the first warnings."""

    source: tuple[Task, ...]
    tasks: tuple[Task, ...]
    used: tuple[Task, ...]
    lines: tuple[str, ...]


def _kinds(tasks: Sequence[Task]) -> str:
    """The cells the tasks were looked up in, in plan order, each once: the kind, with its risk
    when that is not the kind's own."""
    return ", ".join(dict.fromkeys(cell_name(task) for task in tasks))


def _no_version(written: str, name: str) -> str:
    """Line M4."""
    return (
        f'"{written}" names no version, so it is read as {name}, the newest recorded version of '
        "that line."
    )


def _standing_in(asked: str, used: str, tasks: Sequence[Task]) -> str:
    """Line M2: one per asked model and stand-in, its kinds in plan order."""
    asked_version, used_version = parse(asked), parse(used)
    assert asked_version is not None and used_version is not None
    side = "before" if _earlier(used_version[1], asked_version[1]) else "after"
    return (
        f"{asked} has no recorded run for {_kinds(tasks)}. For these, this is the range of "
        f"{used}, the version {side} it, not a forecast for {asked}."
    )


def _no_stand_in(model: Model, asked: str, tasks: Sequence[Task]) -> str:
    """Line M3: no version of the line has a run there, so the cell mixes models. Its medians
    follow the rule of line M1; its recorded cells print only when it has some."""
    line = (
        f"{asked} has no recorded run for {_kinds(tasks)}, and no other version of its line has "
        f"one, so this mixes models.{two_models(model, tasks)}"
    )
    own = sorted(
        ((n, kind, risk) for (kind, risk, name), (n, _) in model.cells.items() if name == asked),
        key=lambda cell: (-cell[0], cell[1], cell[2]),
    )[:3]
    if own:
        line += f" Its recorded runs are under: {', '.join(f'{k} x {r} ({n})' for n, k, r in own)}."
    return line


def read(model: Model, tasks: Sequence[Task]) -> Reading:
    """Read a plan's model names and find each task's stand-in, against the fitted rows. A task
    whose lookup cannot reach the model gets no stand-in and no sentence, and neither does one
    whose stand-in has no run at the task's size: the range would be no model's."""
    recorded = {name for _, _, name in model.cells}
    groups: dict[tuple[str, ...], list[Task]] = {}
    read_tasks: list[Task] = []
    used_tasks: list[Task] = []
    for task in tasks:
        asked, no_version = _asked(task, recorded)
        used = None
        if no_version:
            groups.setdefault(("name", task.model or "", asked.model or ""), [])
        if asked.model is not None and model_cell(model, asked) is not None:
            used = stand_in(model.cells, asked.kind, asked.risk, asked.model)
            if (
                used is not None
                and model_cell(model, replace(asked, model=used)) not in model.nodes
            ):
                used = None  # its runs are at other sizes, so the lookup would not end at them
            elif _without_run(model, asked, asked.model):
                groups.setdefault(("used", asked.model, used or ""), []).append(asked)
        read_tasks.append(asked)
        used_tasks.append(asked if used is None else replace(asked, model=used))
    return Reading(tuple(tasks), tuple(read_tasks), tuple(used_tasks), tuple(_lines(model, groups)))


def untold(reading: Reading, used: Sequence[Task]) -> tuple[tuple[str, str, str], ...]:
    """Stand-ins of another lookup of the same tasks that the reading's own lines do not name:
    (the tasks' cells, the model asked, the stand-in), in plan order. `--tokens` labels them."""
    groups: dict[tuple[str, str], list[Task]] = {}
    for asked, told, found in zip(reading.tasks, reading.used, used, strict=True):
        if asked.model and found.model and found.model not in (asked.model, told.model):
            groups.setdefault((asked.model, found.model), []).append(asked)
    return tuple((_kinds(tasks), *names) for names, tasks in groups.items())


def _without_run(model: Model, task: Task, asked: str) -> bool:
    """Whether the asked model has a line and no completed run in the task's cell: M2 or M3."""
    return parse(asked) is not None and (task.kind, task.risk, asked) not in model.cells


def _lines(model: Model, groups: Mapping[tuple[str, ...], Sequence[Task]]) -> list[str]:
    lines = []
    for (what, asked, name), members in groups.items():
        if what == "name":
            lines.append(_no_version(asked, name))
        elif name:
            lines.append(_standing_in(asked, name, members))
        else:
            lines.append(_no_stand_in(model, asked, members))
    return lines
