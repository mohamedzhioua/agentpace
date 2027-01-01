"""All the math: from past runs to P50/P80/P90 for a plan of tasks.

Only pre-run facts predict a duration. `tool_calls`, `tokens`, `retries` and `outcome` describe
what happened during a run, so using them would leak the answer. Stored `size` is measured after
the run too, so it joins only with `use_size=True`.

A run's log duration is modeled as

    log d = mu(cell) + delta(cell) + b(session) + e

mu      Cell mean, shrunk toward its parent cell. Thin cells lean on their parents.
delta   Uncertainty about mu. Drawn once per cell, per simulation, not per task. If each task drew
        its own, a 100-task plan would average the uncertainty away.
b       Shared by every task in one session. Same repo, same model, same day. Without it, totals
        of many tasks concentrate and ranges come out falsely narrow.
e       Within-session noise, resampled from real residuals so the real tail shape survives.

Rows can be weighted by 1/sqrt(runs in that session), because one automated session can hold
hundreds of near-identical runs. `n_eff` is the Kish effective sample size under those weights, and
it is what pooling thresholds use. Without weights it equals n. The published backtest found no
measurable gain from weighting, so the default is unweighted, and the option stays as a candidate.

A plan total is then simulated:

    T = max(critical path, total work / P)

P is sampled from what real sessions at that concurrency achieved. This is a lower-bound makespan
with a learned throughput term, not a task scheduler.
"""

from __future__ import annotations

import math
import random
import statistics
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from agentpace import classify
from agentpace.schema import Row

if TYPE_CHECKING:
    from agentpace.model_line import Reading

QUANTILES = (0.5, 0.8, 0.9)
POOL_MIN = 30  # cells below this effective size are pooled, widened and warned about
MIN_ROWS = 10
MIN_SESSION_RUNS = 5  # sessions smaller than this are too noisy to measure a session effect
MIN_BUCKET_SESSIONS = 5
DEFAULT_DRAWS = 20_000
DEFAULT_SEED = 20261107


@dataclass(frozen=True)
class Method:
    """How cells are formed. Every backtest candidate is one of these, simplest first."""

    name: str
    depth: int  # 0 global, 1 kind, 3 model x kind x risk
    shrink: bool
    session_weights: bool


METHODS = (
    Method("global", depth=0, shrink=False, session_weights=False),
    Method("kind", depth=1, shrink=False, session_weights=False),
    Method("backoff", depth=3, shrink=False, session_weights=False),
    Method("shrunk", depth=3, shrink=True, session_weights=False),
    Method("weighted", depth=3, shrink=True, session_weights=True),
)
METHOD_BY_NAME = {method.name: method for method in METHODS}
# Set by the pre-registered selection in `agentpace backtest`. A test keeps them in step.
DEFAULT_METHOD = "shrunk"


def quantile(ordered: Sequence[float], q: float) -> float:
    """Linear interpolation between order statistics (Hyndman-Fan type 7)."""
    if not ordered:
        raise ValueError("no values")
    position = q * (len(ordered) - 1)
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def _kish(weights: Sequence[float]) -> float:
    total = sum(weights)
    return total * total / sum(w * w for w in weights) if total else 0.0


def _weighted_mean(values: Sequence[float], weights: Sequence[float]) -> float:
    return sum(v * w for v, w in zip(values, weights, strict=True)) / sum(weights)


def _weighted_variance(values: Sequence[float], weights: Sequence[float], mean: float) -> float:
    return sum(w * (v - mean) ** 2 for v, w in zip(values, weights, strict=True)) / sum(weights)


@dataclass
class Pool:
    """Residuals to resample from, with cumulative weights for fast draws."""

    values: list[float]
    cumulative: list[float]

    @classmethod
    def build(cls, pairs: Sequence[tuple[float, float]]) -> Pool:
        total = sum(weight for _, weight in pairs)
        center = sum(value * weight for value, weight in pairs) / total if total else 0.0
        values: list[float] = []
        cumulative: list[float] = []
        running = 0.0
        for value, weight in pairs:
            running += weight
            values.append(value - center)  # the location belongs to mu, not to the pool
            cumulative.append(running)
        return cls(values, cumulative)

    def draw(self, rng: random.Random, count: int) -> list[float]:
        if not self.values:
            return [0.0] * count
        return rng.choices(self.values, cum_weights=self.cumulative, k=count)


@dataclass
class Node:
    """One cell at one level of the hierarchy."""

    key: tuple[str, ...]
    n: int
    n_eff: float
    mean: float
    mu: float
    v: float  # variance of our belief about mu
    sigma2: float
    pairs: list[tuple[float, float]] = field(default_factory=list)
    pool: Pool | None = None


@dataclass(frozen=True)
class Located:
    """The answer to "which cell does this task fall in?"."""

    mu: float
    v: float
    pool: Pool
    n: int
    n_eff: float
    label: str
    pooled_from: str
    thin: bool
    # Where the walk stopped, for the warning only: the path level whose value had no node, the
    # deepest node it did reach, and that node's run count.
    missing: str | None = None
    parent: str = "all"
    parent_n: int = 0


@dataclass(frozen=True)
class ThroughputBucket:
    low: int
    high: int
    values: tuple[float, ...]

    @property
    def median(self) -> float:
        return statistics.median(self.values)


OUTCOMES = ("completed", "failed", "unknown")


@dataclass(frozen=True)
class HarnessOutcomes:
    """One harness's recorded outcomes among the loaded rows."""

    harness: str
    rows: int
    completed: int
    failed: int
    unknown: int


@dataclass(frozen=True)
class OutcomeSummary:
    """Recorded harness outcomes of every row an estimate loaded, never per cell. They describe
    how a run ended in its harness, not whether the task was accepted. Only completed runs with a
    duration train the fit; the counts are shown, never used to widen a range."""

    rows: int = 0
    completed: int = 0
    failed: int = 0
    unknown: int = 0
    completed_without_duration: int = 0
    by_harness: tuple[HarnessOutcomes, ...] = ()


def outcome_summary(rows: Iterable[Row]) -> OutcomeSummary:
    """Count outcomes by harness. Pure counting: no random draw, and no row is changed."""
    counts: dict[str, Counter[str]] = defaultdict(Counter)
    without_duration = 0
    for row in rows:
        harness, outcome = row["harness"], row["outcome"]
        if outcome not in OUTCOMES:
            raise ValueError("a row has an outcome other than completed, failed or unknown")
        if not isinstance(harness, str):
            raise ValueError("a row has a harness that is not a name")
        counts[harness][outcome] += 1
        if outcome == "completed" and row["duration_s"] <= 0:
            without_duration += 1
    by_harness = tuple(
        HarnessOutcomes(
            harness=harness,
            rows=sum(counts[harness].values()),
            completed=counts[harness]["completed"],
            failed=counts[harness]["failed"],
            unknown=counts[harness]["unknown"],
        )
        for harness in sorted(counts)
    )
    return OutcomeSummary(
        rows=sum(h.rows for h in by_harness),
        completed=sum(h.completed for h in by_harness),
        failed=sum(h.failed for h in by_harness),
        unknown=sum(h.unknown for h in by_harness),
        completed_without_duration=without_duration,
        by_harness=by_harness,
    )


@dataclass
class Model:
    """A fitted estimator."""

    method: Method
    path: tuple[str, ...]
    root: Node
    nodes: dict[tuple[str, ...], Node]
    tau2: dict[int, float]
    session_effects: list[float]
    buckets: list[ThroughputBucket]
    rows_used: int
    rows_excluded: int
    outcomes: OutcomeSummary
    # Bookkeeping for the `Rows:` line: ISO weeks of the completed runs the fit used, overall and
    # latest by model. Nothing here is read to compute a range.
    first_week: str
    last_week: str
    model_last_week: dict[str, str]
    # Completed runs and their median seconds by kind x risk x model, for the warnings that name
    # what the rows hold. Bookkeeping too: never read to compute a range.
    cells: dict[tuple[str, str, str], tuple[int, float]]

    def locate(self, query: Mapping[str, str | None]) -> Located:
        """Walk down the hierarchy as far as the query and the data allow."""
        node = self.root
        mu, v = node.mu, node.v
        pool_node = node
        prefix: tuple[str, ...] = ()
        missing: str | None = None
        parent, parent_n = "all", 0
        for depth, name in enumerate(self.path, start=1):
            value = query.get(name)
            if value is None:
                break
            prefix = (*prefix, value)
            child = self.nodes.get(prefix)
            if child is None:
                # Never seen: the parent's mean, plus the spread between sibling cells.
                v += self.tau2.get(depth, 0.0)
                missing, parent, parent_n = name, " x ".join(prefix[:-1]) or "all", node.n
                break
            node, mu, v = child, child.mu, child.v
            if child.n_eff >= POOL_MIN:
                pool_node = child
        assert pool_node.pool is not None
        return Located(
            mu=mu,
            v=v,
            pool=pool_node.pool,
            n=0 if missing is not None else node.n,
            n_eff=0.0 if missing is not None else node.n_eff,
            label=" x ".join(prefix) or "all",
            pooled_from=" x ".join(pool_node.key) or "all",
            thin=missing is not None or node.n_eff < POOL_MIN,
            missing=missing,
            parent=parent,
            parent_n=parent_n,
        )

    def throughput(self, cap: int) -> ThroughputBucket | None:
        if not self.buckets:
            return None
        # A cap between observed peaks uses the nearest bucket at or below it.
        reachable = [bucket for bucket in self.buckets if bucket.low <= cap]
        return reachable[-1] if reachable else self.buckets[0]


def _session_weights(rows: Sequence[Row], enabled: bool) -> list[float]:
    if not enabled:
        return [1.0] * len(rows)
    sizes = Counter(row["batch"] for row in rows)
    return [1.0 / math.sqrt(sizes[row["batch"]]) for row in rows]


def _make_node(key: tuple[str, ...], members: Sequence[tuple[float, float]]) -> Node:
    logs = [value for value, _ in members]
    weights = [weight for _, weight in members]
    mean = _weighted_mean(logs, weights)
    return Node(
        key=key,
        n=len(members),
        n_eff=_kish(weights),
        mean=mean,
        mu=mean,
        v=0.0,
        sigma2=_weighted_variance(logs, weights, mean),
    )


def _between_variance(children: Mapping[tuple[str, ...], Sequence[Node]], sigma2: float) -> float:
    """Method-of-moments estimate of the spread between cells, clamped at zero."""
    q = c = 0.0
    df = 0
    for siblings in children.values():
        h = [node.n_eff for node in siblings]
        total = sum(h)
        center = sum(a * node.mean for a, node in zip(h, siblings, strict=True)) / total
        q += sum(a * (node.mean - center) ** 2 for a, node in zip(h, siblings, strict=True))
        c += total - sum(a * a for a in h) / total
        df += len(siblings) - 1
    return max(0.0, (q - df * sigma2) / c) if c > 0 else 0.0


def _fit_means(
    keys: Sequence[tuple[str, ...]],
    logs: Sequence[float],
    weights: Sequence[float],
    depth: int,
    shrink: bool,
) -> tuple[Node, dict[tuple[str, ...], Node], dict[int, float]]:
    root = _make_node((), list(zip(logs, weights, strict=True)))
    root.v = root.sigma2 / root.n_eff
    nodes: dict[tuple[str, ...], Node] = {}
    tau2: dict[int, float] = {}
    for level in range(1, depth + 1):
        groups: dict[tuple[str, ...], list[tuple[float, float]]] = defaultdict(list)
        for key, value, weight in zip(keys, logs, weights, strict=True):
            groups[key[:level]].append((value, weight))
        level_nodes = {key: _make_node(key, members) for key, members in sorted(groups.items())}
        within = sum(n.sigma2 * n.n_eff for n in level_nodes.values())
        sigma2 = within / sum(n.n_eff for n in level_nodes.values())
        children: dict[tuple[str, ...], list[Node]] = defaultdict(list)
        for key, node in level_nodes.items():
            children[key[:-1]].append(node)
        tau2[level] = _between_variance(children, sigma2) if shrink else 0.0
        k = sigma2 / tau2[level] if tau2[level] > 0 else math.inf
        for key, node in level_nodes.items():
            parent = nodes.get(key[:-1], root)
            if shrink:
                w = node.n_eff / (node.n_eff + k)
                belief = sigma2 / (node.n_eff + k) if math.isfinite(k) else 0.0
            else:
                w = 1.0 if node.n_eff >= POOL_MIN else 0.0
                belief = sigma2 / node.n_eff if w else 0.0
            node.mu = w * node.mean + (1 - w) * parent.mu
            node.v = belief + (1 - w) ** 2 * parent.v
        nodes.update(level_nodes)
    return root, nodes, tau2


def _session_split(
    rows: Sequence[Row], residuals: Sequence[float]
) -> tuple[list[float], list[float | None]]:
    """Split residuals into session effects and within-session noise, so neither counts twice.

    Noise in a session mean is not a session effect, so effects are scaled down by the share of
    variance that is real. Centering removes one degree of freedom, so noise is scaled back up.
    """
    groups: dict[str, list[int]] = defaultdict(list)
    for index, row in enumerate(rows):
        groups[row["batch"]].append(index)
    means = {batch: statistics.fmean(residuals[i] for i in ids) for batch, ids in groups.items()}
    noise: list[float | None] = [None] * len(rows)
    within = []
    for batch, ids in groups.items():
        size = len(ids)
        if size < 2:
            continue
        scale = math.sqrt(size / (size - 1))
        for i in ids:
            noise[i] = (residuals[i] - means[batch]) * scale
            within.append(noise[i])
    large = [batch for batch, ids in groups.items() if len(ids) >= MIN_SESSION_RUNS]
    if len(large) < MIN_SESSION_RUNS or not within:
        return [], list(residuals)
    observed = [means[batch] for batch in large]
    variance = statistics.pvariance(observed, statistics.fmean(observed))
    sigma2 = statistics.fmean(value * value for value in within if value is not None)
    sampling = statistics.fmean(sigma2 / len(groups[batch]) for batch in large)
    keep = math.sqrt(max(0.0, 1 - sampling / variance)) if variance > 0 else 0.0
    return sorted(value * keep for value in observed), noise


def _throughput(rows: Sequence[Row]) -> list[ThroughputBucket]:
    """What sessions achieved: work divided by span, by peak concurrency, kept non-decreasing."""
    groups: dict[str, list[Row]] = defaultdict(list)
    for row in rows:
        groups[row["batch"]].append(row)
    by_peak: dict[int, list[float]] = defaultdict(list)
    for members in groups.values():
        if len(members) < 2:
            continue
        work = sum(row["duration_s"] for row in members)
        first = min(row["offset_s"] for row in members)
        last = max(row["offset_s"] + row["duration_s"] for row in members)
        peak = max(row["parallel_agents"] for row in members)
        by_peak[peak].append(work / max(last - first, 1))
    merged: list[tuple[int, int, list[float]]] = []
    for peak in sorted(by_peak):
        values = by_peak[peak]
        if merged and len(merged[-1][2]) < MIN_BUCKET_SESSIONS:
            low, _, held = merged.pop()
            merged.append((low, peak, held + values))
        else:
            merged.append((peak, peak, list(values)))
    if len(merged) > 1 and len(merged[-1][2]) < MIN_BUCKET_SESSIONS:
        _, high, tail = merged.pop()
        low, _, held = merged.pop()
        merged.append((low, high, held + tail))
    # Pool adjacent violators: more agents must not look worse than fewer.
    index = 0
    while index + 1 < len(merged):
        left, right = merged[index], merged[index + 1]
        if statistics.median(left[2]) > statistics.median(right[2]):
            merged[index : index + 2] = [(left[0], right[1], left[2] + right[2])]
            index = max(index - 1, 0)
        else:
            index += 1
    return [ThroughputBucket(low, high, tuple(sorted(values))) for low, high, values in merged]


def _usable(rows: Iterable[Row]) -> list[Row]:
    return [row for row in rows if row["outcome"] == "completed" and row["duration_s"] > 0]


def fit(rows: Sequence[Row], method: str = DEFAULT_METHOD, use_size: bool = False) -> Model:
    chosen = METHOD_BY_NAME[method]
    outcomes = outcome_summary(rows)
    usable = _usable(rows)
    if len(usable) < MIN_ROWS:
        raise ValueError(f"need at least {MIN_ROWS} completed runs, found {len(usable)}")
    path = ("task_kind", "size", "risk", "model") if use_size else ("task_kind", "risk", "model")
    depth = min(chosen.depth + 1, len(path)) if use_size and chosen.depth else chosen.depth
    keys = [tuple(row[name] for name in path) for row in usable]
    logs = [math.log(row["duration_s"]) for row in usable]
    weights = _session_weights(usable, chosen.session_weights)
    root, nodes, tau2 = _fit_means(keys, logs, weights, depth, chosen.shrink)
    finest = [nodes.get(key[:depth], root) if depth else root for key in keys]
    residuals = [value - node.mu for value, node in zip(logs, finest, strict=True)]
    effects, noise = _session_split(usable, residuals)
    for key, value, weight in zip(keys, noise, weights, strict=True):
        if value is None:
            continue
        root.pairs.append((value, weight))
        for level in range(1, depth + 1):
            nodes[key[:level]].pairs.append((value, weight))
    for node in (root, *nodes.values()):
        node.pool = Pool.build(node.pairs)
    weeks = [row["week"] for row in usable]
    latest: dict[str, str] = {}
    for row in usable:
        if row["model"] not in latest or row["week"] > latest[row["model"]]:
            latest[row["model"]] = row["week"]
    durations: dict[tuple[str, str, str], list[float]] = defaultdict(list)
    for row in usable:
        durations[(row["task_kind"], row["risk"], row["model"])].append(row["duration_s"])
    return Model(
        method=chosen,
        path=path[:depth],
        root=root,
        nodes=nodes,
        tau2=tau2,
        session_effects=effects,
        buckets=_throughput(usable),
        rows_used=len(usable),
        rows_excluded=len(rows) - len(usable),
        outcomes=outcomes,
        first_week=min(weeks),
        last_week=max(weeks),
        model_last_week=latest,
        cells={
            key: (len(values), statistics.median(values))
            for key, values in sorted(durations.items())
        },
    )


@dataclass(frozen=True)
class Task:
    id: str
    kind: str
    risk: str = "normal"
    size: str | None = None
    model: str | None = None
    depends_on: tuple[str, ...] = ()
    # The plan's risk as written, kept to say when the lookup used another; None when omitted.
    risk_given: str | None = None
    # True when the written model was read as its public family, to say so in a warning.
    # Left out of equality: it changes no lookup, so `compare` still sees the same tasks.
    model_as_family: bool = field(default=False, compare=False)
    # The model as the plan spells it, for `model_line.read`: a short name such as `gpt-6-2-sol`
    # loses its line in its family. None when not known. Left out of equality as well.
    model_written: str | None = field(default=None, compare=False)


@dataclass(frozen=True)
class TaskRange:
    id: str
    p50: float
    p80: float
    p90: float
    cell: str
    n: int
    n_eff: float
    criticality: float
    # The model the plan asked for, as read, and the one whose cell was used: another version of
    # its line when the asked one has no run there (ruling for 0.20, point 1). None for no model;
    # `model_used` is None too when the lookup stopped at a broader level than the model.
    model_asked: str | None = None
    model_used: str | None = None


@dataclass(frozen=True)
class HumanPart:
    """Review, testing, decisions and waiting between agent turns. Never derived from agent time:
    until it is measured, it is reported as not measured. No allowance for it is added to the
    total; `included_in_total` stays False for that reason, and waits shorter than the idle cap sit
    inside the session clock regardless. A review capacity the user states with `--review-capacity`
    is carried verbatim as theirs: nothing is parsed or computed from it, and it never touches the
    range."""

    status: str = "not measured"
    included_in_total: bool = False
    # Filled only from the user's own history by `agentpace turns`, never from agent time.
    source: str | None = None
    per_turn_p50: float | None = None
    per_turn_p80: float | None = None
    per_turn_p90: float | None = None
    gaps: int | None = None
    sessions: int | None = None
    # The user's own figure, verbatim, set only by `estimate --review-capacity`; never by `score`.
    review_capacity_stated: str | None = None


@dataclass(frozen=True)
class PlanRange:
    p50: float
    p80: float
    p90: float
    tasks: tuple[TaskRange, ...]
    critical_path: tuple[str, ...]
    critical_path_share: float
    agent_cap: int
    effective_parallelism: float | None
    parallelism_sessions: int
    throughput_bound_share: float
    method: str
    size_used: bool
    rows_used: int
    rows_excluded: int
    draws: int
    seed: int
    warnings: tuple[str, ...]
    # Weeks of the completed runs the fit used, and the latest week of each model the plan names
    # (None for a model with no completed run). Weeks, never an age, so the text does not change
    # with the calendar.
    rows_first_week: str | None = None
    rows_last_week: str | None = None
    model_last_week: dict[str, str | None] = field(default_factory=dict)
    human: HumanPart = HumanPart()
    outcomes: OutcomeSummary = OutcomeSummary()
    # What the text prints after `Model: `, under the total. Each sentence is also a warning,
    # first in `warnings`, so the JSON leaves this out: it would say the same thing twice.
    model_lines: tuple[str, ...] = ()
    # The cap the simulation used, set only for a plan read at the plan boundary (ruling for 0.20,
    # point 3): `agent_cap` or, when smaller, the most tasks the plan can run at once. There a plan
    # of one task also totals its task row. None for a plan simulated as given, as the backtest's.
    agent_cap_used: int | None = None

    @property
    def cap_used(self) -> int:
        """The cap the total was simulated at."""
        return self.agent_cap if self.agent_cap_used is None else self.agent_cap_used

    @property
    def one_task(self) -> bool:
        """A plan of one task read at the plan boundary, whose total is its task row."""
        return self.agent_cap_used is not None and len(self.tasks) == 1


def topological_order(tasks: Sequence[Task]) -> list[Task]:
    by_id = {task.id: task for task in tasks}
    if len(by_id) != len(tasks):
        raise ValueError("task ids must be unique")
    waiting = {task.id: len(set(task.depends_on)) for task in tasks}
    followers: dict[str, list[str]] = defaultdict(list)
    for task in tasks:
        for dependency in set(task.depends_on):
            if dependency not in by_id:
                raise ValueError(f"task {task.id!r} depends on unknown task {dependency!r}")
            followers[dependency].append(task.id)
    ready = sorted(task_id for task_id, count in waiting.items() if count == 0)
    order: list[Task] = []
    while ready:
        current = ready.pop(0)
        order.append(by_id[current])
        for follower in sorted(followers[current]):
            waiting[follower] -= 1
            if waiting[follower] == 0:
                ready.append(follower)
    if len(order) != len(tasks):
        raise ValueError("the task graph has a cycle")
    return order


def most_at_once(tasks: Sequence[Task], cap: int | None = None) -> int:
    """The most tasks of a plan that can run at once: the largest set in which none depends on
    another, directly or through others. By Dilworth's theorem that is the number of tasks less
    the largest matching of each task with one that waits on it, directly or not. With `cap`, the
    smaller of the two, and no matching when a layer of the plan already holds `cap` tasks."""
    order = topological_order(tasks)
    layer: dict[str, int] = {}
    for task in order:
        layer[task.id] = max((layer[dependency] + 1 for dependency in task.depends_on), default=0)
    # Tasks of one layer never wait on each other, so the widest layer can run at once.
    widest = max(Counter(layer.values()).values(), default=0)
    enough = len(order) if cap is None else min(cap, len(order))
    if widest >= enough:
        return enough
    index = {task.id: position for position, task in enumerate(order)}
    # waiting[i]: a bit for each task that waits on task i, directly or through others.
    waiting = [0] * len(order)
    for task in reversed(order):
        below = waiting[index[task.id]] | 1 << index[task.id]
        for dependency in set(task.depends_on):
            waiting[index[dependency]] |= below
    return min(enough, len(order) - _matching(waiting))


def _bits(mask: int) -> Iterator[int]:
    """The positions of the bits set in `mask`, lowest first."""
    while mask:
        bit = mask & -mask
        mask ^= bit
        yield bit.bit_length() - 1


def _matching(edges: Sequence[int]) -> int:
    """The size of a largest matching from each left node to the right nodes set in its bits, by
    Hopcroft and Karp: each round finds the shortest augmenting paths and takes as many of them
    as share no node, so few rounds are needed."""
    owner: dict[int, int] = {}  # right node -> the left node it is matched with
    held: dict[int, int] = {}  # left node -> its right node
    free = (1 << len(edges)) - 1  # the right nodes matched with none
    while True:
        starts = [left for left in range(len(edges)) if left not in held]
        layers: list[int] = []  # the right nodes first reached at each step of a path
        frontier, unseen = starts, (1 << len(edges)) - 1
        while frontier:
            fresh = 0
            for left in frontier:
                fresh |= edges[left]
            fresh &= unseen
            unseen ^= fresh
            layers.append(fresh)
            if fresh & free:
                break
            frontier = [owner[right] for right in _bits(fresh)]
        else:  # no path ends at a free right node: the matching is a largest one
            return len(held)
        layers[-1] &= free
        for start in starts:
            lefts: list[int] = [start]
            rights: list[int] = []
            while lefts:
                depth = len(lefts) - 1
                options = edges[lefts[-1]] & layers[depth]
                if not options:  # a dead end: step back
                    lefts.pop()
                    if rights:
                        rights.pop()
                    continue
                bit = options & -options
                layers[depth] ^= bit  # a round tries each right node once
                rights.append(bit.bit_length() - 1)
                if depth == len(layers) - 1:  # free: flip the path back to `start`
                    free ^= bit
                    for left, right in zip(lefts, rights, strict=True):
                        owner[right], held[left] = left, right
                    break
                lefts.append(owner[rights[-1]])


def _clamped_exp(value: float) -> float:
    return math.exp(min(value, 30.0))


_LEVEL = {"task_kind": "kind", "size": "size", "risk": "risk", "model": "model"}
_LEVELS = {"task_kind": "kinds", "size": "sizes", "risk": "risk levels", "model": "models"}
_PREFIX = {"task_kind": "kind", "size": "at size", "risk": "at risk", "model": "with model"}


def _and(items: Sequence[str]) -> str:
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


def _unseen_note(model: Model, task: Task, cell: Located, models: Sequence[str | None] = ()) -> str:
    """Say which level had no recorded run, what the task supplied below it, and what the range
    leaned on instead. `models` are those of every task the note stands for, `task` first. Reads
    the fitted nodes only: no draw, no counterfactual cell."""
    assert cell.missing is not None
    query = {"task_kind": task.kind, "risk": task.risk, "model": task.model, "size": task.size}
    depth = model.path.index(cell.missing) + 1
    reached = model.path[:depth]
    has = " ".join(f"{_PREFIX[name]} {query[name]}" for name in reached)
    supplied = [
        f"{_LEVEL[name]} {query[name]}" for name in model.path[depth:] if query[name] is not None
    ]
    dropped = ""
    if supplied:
        dropped = f", so {_and(supplied)} {'was' if len(supplied) == 1 else 'were'} not used"
    if cell.parent == cell.pooled_from:
        source = f"Mean and residuals from {cell.parent} (n={cell.parent_n})"
    else:
        source = (
            f"Mean from {cell.parent} (n={cell.parent_n}); residuals pooled from {cell.pooled_from}"
        )
    key = tuple(str(query[name]) for name in reached[:-1])
    siblings = sorted(
        (node for k, node in model.nodes.items() if len(k) == depth and k[:-1] == key),
        key=lambda node: (-node.n, node.key[-1]),
    )
    listed = ", ".join(f"{node.key[-1]} ({node.n})" for node in siblings)
    levels = _LEVELS[cell.missing]
    under = f" under {cell.parent}" if cell.parent != "all" else ""
    return (
        f"cell {cell.label}: n=0. No recorded run has {has}{dropped}. {source}; interval widened "
        f"by the spread between {levels}. Recorded {levels}{under}: {listed}."
        f"{_feature_way_out(model, task, cell, models or (task.model,))}"
    )


def _feature_way_out(model: Model, task: Task, cell: Located, models: Sequence[str | None]) -> str:
    """Ingest cannot tell refactor or migration work from feature work, so the rows may hold no
    run of either kind: say where such runs went, and how to reach them, with the count for each
    of `models`, the models of the tasks that share the note, in plan order."""
    if cell.missing != "task_kind" or task.kind not in ("refactor", "migration"):
        return ""
    counts = []
    for name in dict.fromkeys(name for name in models if name is not None):
        runs = model.cells.get(("feature", "normal", name), (0, 0.0))[0]
        if runs:
            counts.append(f"for {name} that is {runs} run{'' if runs == 1 else 's'}")
    count = f"; {_and(counts)}" if counts else ""
    return (
        f" The rows record implementation work of any kind as feature{count}. "
        "Give the task kind feature to use them."
    )


def model_cell(model: Model, task: Task) -> tuple[str, ...] | None:
    """The key of the finest cell of the task's lookup, its model's. None when the lookup cannot
    get that far: the method's cells have no model level, or the task leaves a level out, as one
    with no size does under `--use-size`."""
    query = {"task_kind": task.kind, "risk": task.risk, "model": task.model, "size": task.size}
    key = tuple(value for name in model.path if (value := query[name]) is not None)
    return key if "model" in model.path and len(key) == len(model.path) else None


def _model_used(model: Model, task: Task) -> str | None:
    """The model whose cell the task's lookup ended at, with runs or without; None when the
    lookup stopped above the model level."""
    key = model_cell(model, task)
    return task.model if key is not None and key[:-1] in model.nodes else None


def cell_name(task: Task) -> str:
    """The kind x risk cell a task was looked up in, as the `Model:` line names it: the kind alone
    when the risk is its kind's own, else both, so a task at another risk is not read as its kind's
    default cell."""
    if task.risk == classify.kind_default_risk(task.kind):
        return task.kind
    return f"{task.kind} x {task.risk}"


def two_models(model: Model, tasks: Sequence[Task]) -> str:
    """The medians of the two models with the most completed runs in the first task's kind x risk
    cell that holds two with `POOL_MIN` or more, the shorter first; empty when no task has one.
    Lines M1 and M3 of the ruling for 0.20 end with it. Reads `Model.cells` only."""
    from agentpace import render

    for task in tasks:
        recorded = [
            (n, median, name)
            for (kind, risk, name), (n, median) in model.cells.items()
            if (kind, risk) == (task.kind, task.risk) and n >= POOL_MIN
        ]
        if len(recorded) < 2:
            continue
        largest = sorted(recorded, key=lambda cell: (-cell[0], cell[2]))[:2]
        first, second = sorted(largest, key=lambda cell: (cell[1], cell[2]))
        return (
            f" The median {cell_name(task)} run took {render.duration(first[1])} with "
            f"{first[2]} (n={first[0]}) and {render.duration(second[1])} with {second[2]} "
            f"(n={second[0]})."
        )
    return ""


def _mixed_models(model: Model, tasks: Sequence[Task], ending: str) -> str | None:
    """Line M1 of the ruling for 0.20: a task with no model is looked up across every model, so
    say so, with the medians of the two largest models in the first cell where two are well
    recorded. The range itself is not changed: that waits for a registration."""
    unnamed = [task for task in tasks if task.model is None]
    if not unnamed:
        return None
    return f"none named, so this mixes models.{two_models(model, unnamed)} {ending}"


ADD_MODEL = 'Add "model" to the plan.'
ADD_MODEL_FLAG = "Add --model."  # line M1's ending for a plan from `--tasks`
PLAN_KEYS = frozenset({"agent_cap", "model", "tasks"})
TASK_KEYS = frozenset({"id", "kind", "risk", "size", "model", "depends_on"})
# People's own notes in a plan, never a misspelt key: they are not counted as unread.
NOTE_KEYS = frozenset({"$schema", "name", "title", "description", "notes"})


def unread_keys(document: Mapping[str, Any]) -> int:
    """How many keys of a valid plan, and of its tasks, agentpace does not read. Call it after
    `tasks_from_json`, which checks the shape. Only the count is kept: a key is plan text."""

    def unread(item: Mapping[str, Any], known: frozenset[str]) -> int:
        return sum(
            1
            for key in item
            if key not in known and key not in NOTE_KEYS and not str(key).startswith("_")
        )

    return unread(document, PLAN_KEYS) + sum(unread(task, TASK_KEYS) for task in document["tasks"])


def unread_note(keys: int) -> str:
    """The warning for keys a plan holds that were not read, by count only."""
    said = "1 key in this plan was not read"
    if keys != 1:
        said = f"{keys} keys in this plan were not read"
    return (
        f"{said}. A plan has agent_cap, model and tasks; a task has id, kind, risk, size, model "
        "and depends_on."
    )


def _warnings(
    model: Model,
    tasks: Sequence[Task],
    located: Mapping[str, Located],
    named: Sequence[Task] | None = None,
) -> list[str]:
    """The notes on each cell the tasks were looked up in, then on what the plan wrote. `named`
    are the tasks with the models the plan asked for, when `tasks` were looked up under others."""
    notes: list[str] = []
    seen: set[str] = set()
    for task in tasks:
        cell = located[task.id]
        if cell.thin and cell.label not in seen:
            seen.add(cell.label)
            below = (
                f"cell {cell.label}: n={cell.n}, effective n={cell.n_eff:.1f}, below {POOL_MIN}."
            )
            if cell.missing is not None:
                sharing = [other.model for other in tasks if located[other.id].label == cell.label]
                notes.append(_unseen_note(model, task, cell, sharing))
            elif cell.label == "all":
                notes.append(f"{below} Interval widened.")
            else:
                mean = "shrunk toward" if model.method.shrink else "taken from"
                notes.append(
                    f"{below} Mean {mean} broader cells; residuals pooled from "
                    f"{cell.pooled_from}; interval widened."
                )
    if "size" not in model.path and any(task.size for task in tasks):
        notes.append(
            "size ignored: stored size is measured after a run, so it is left out unless you "
            "pass --use-size."
        )
    changed = [
        f"{task.id} ({task.risk_given} -> {task.risk})"
        for task in tasks
        if task.risk_given is not None and task.risk_given != task.risk
    ]
    if changed:
        notes.append(
            f"risk as written was not used for {', '.join(changed)}: in the recorded runs, risk "
            "is the agent's role (review and research agents low, migration agents high, "
            "everything else normal), not how hard or how reversible the work is, so each took "
            "the risk recorded for its kind. Pass --use-risk to look the values up as written."
        )
    families = [f"{task.id} ({task.model})" for task in named or tasks if task.model_as_family]
    if families:
        notes.append(
            f"model read as its public family for {', '.join(families)}: rows store the family, "
            "so a dated, dotted or provider-prefixed id is looked up under it."
        )
    return notes


def estimate(
    model: Model,
    tasks: Sequence[Task],
    agent_cap: int,
    draws: int = DEFAULT_DRAWS,
    seed: int = DEFAULT_SEED,
    human: HumanPart | None = None,
    unread: int = 0,
    reading: Reading | None = None,
    *,
    boundary: bool = False,
    add_model: str = ADD_MODEL,
) -> PlanRange:
    """Simulate a plan. Every result is a range, so no single number can be misread as a promise.
    `unread` is how many keys the plan held that were not read (`unread_keys`). `reading`, from
    `model_line.read` at the plan boundary, gives the models the tasks are looked up under.

    `boundary` is for a plan a user gave (ruling for 0.20, point 3): the cap used is the smaller
    of `agent_cap` and `most_at_once`, and a plan of one task totals its task row. The backtest
    leaves it off, so it goes on scoring the method as it was. `add_model` ends line M1."""
    plan, _ = simulate(
        model,
        tasks,
        agent_cap,
        draws,
        seed,
        human,
        unread,
        reading,
        boundary=boundary,
        add_model=add_model,
    )
    return plan


def simulate(
    model: Model,
    tasks: Sequence[Task],
    agent_cap: int,
    draws: int = DEFAULT_DRAWS,
    seed: int = DEFAULT_SEED,
    human: HumanPart | None = None,
    unread: int = 0,
    reading: Reading | None = None,
    *,
    boundary: bool = False,
    add_model: str = ADD_MODEL,
) -> tuple[PlanRange, list[float]]:
    """The plan `estimate` returns, with the simulated plan totals it was read from, sorted.
    The random draws are the same with or without `boundary`: only the cap they are read at and
    the total of a plan of one task change."""
    if reading is not None:
        # The spelling is left out of a task's equality, and the reading depends on it.
        made_from = [(task, task.model_written) for task in reading.source]
        if made_from != [(task, task.model_written) for task in tasks]:
            raise ValueError("the reading is of another plan")
        tasks = reading.tasks
    used = {task.id: task for task in (tasks if reading is None else reading.used)}
    if agent_cap < 1:
        raise ValueError("agent_cap must be at least 1")
    if not tasks:
        raise ValueError("a plan needs at least one task")
    if draws < 100:
        raise ValueError("draws must be at least 100")
    order = [used[task.id] for task in topological_order(tasks)]
    cap = most_at_once(tasks, agent_cap) if boundary else agent_cap
    one_task = boundary and len(tasks) == 1
    rng = random.Random(seed)
    located = {
        task.id: model.locate(
            {"task_kind": task.kind, "risk": task.risk, "model": task.model, "size": task.size}
        )
        for task in order
    }
    mixed = _mixed_models(model, tasks, add_model)
    model_lines = (*([] if mixed is None else [mixed]), *(reading.lines if reading else ()))
    # The `Model:` sentences come first: installed skills relay warnings, not the new line.
    notes = [*model_lines, *([unread_note(unread)] if unread else [])]
    asked = {task.id: task for task in tasks}
    notes += _warnings(model, order, located, [asked[task.id] for task in order])

    # Shared draws first, so tasks in one cell and one session really do move together.
    effects = model.session_effects
    shared = rng.choices(effects, k=draws) if effects else [0.0] * draws
    cell_shift: dict[str, list[float]] = {}
    for cell in located.values():
        if cell.label not in cell_shift:
            spread = math.sqrt(cell.v)
            cell_shift[cell.label] = [rng.gauss(0.0, spread) for _ in range(draws)]
    bucket = model.throughput(cap)
    if bucket is None:
        notes.append("no multi-run sessions to learn parallelism from: assuming one at a time.")
        rates = [1.0] * draws
    else:
        rates = [min(rate, float(cap)) for rate in rng.choices(bucket.values, k=draws)]

    sampled: dict[str, list[float]] = {}
    for task in order:
        cell = located[task.id]
        noise = cell.pool.draw(rng, draws)
        shift = cell_shift[cell.label]
        sampled[task.id] = [
            _clamped_exp(cell.mu + delta + b + e)
            for delta, b, e in zip(shift, shared, noise, strict=True)
        ]

    totals: list[float] = []
    critical: Counter[str] = Counter()
    paths: Counter[tuple[str, ...]] = Counter()
    bound = 0
    for i in range(draws):
        finish: dict[str, float] = {}
        previous: dict[str, str | None] = {}
        work = 0.0
        for task in order:
            duration = sampled[task.id][i]
            work += duration
            start = 0.0
            link: str | None = None
            for dependency in task.depends_on:
                if finish[dependency] > start:
                    start, link = finish[dependency], dependency
            finish[task.id] = start + duration
            previous[task.id] = link
        tail = max(finish, key=lambda task_id: finish[task_id])
        longest = finish[tail]
        chain: list[str] = []
        cursor: str | None = tail
        while cursor is not None:
            chain.append(cursor)
            critical[cursor] += 1
            cursor = previous[cursor]
        paths[tuple(reversed(chain))] += 1
        if one_task:  # one agent run: the span of a session is not its measure
            totals.append(longest)
            continue
        throughput = work / rates[i]
        if throughput > longest:
            bound += 1
        totals.append(max(longest, throughput))

    totals.sort()
    task_ranges = []
    for task in tasks:
        ordered = sorted(sampled[task.id])
        cell = located[task.id]
        p50, p80, p90 = (quantile(ordered, q) for q in QUANTILES)
        task_ranges.append(
            TaskRange(
                id=task.id,
                p50=p50,
                p80=p80,
                p90=p90,
                cell=cell.label,
                n=cell.n,
                n_eff=cell.n_eff,
                criticality=critical[task.id] / draws,
                model_asked=task.model,
                model_used=_model_used(model, used[task.id]),
            )
        )
    path, path_count = max(paths.items(), key=lambda item: (item[1], item[0]))
    total_p50, total_p80, total_p90 = (quantile(totals, q) for q in QUANTILES)
    plan = PlanRange(
        p50=total_p50,
        p80=total_p80,
        p90=total_p90,
        tasks=tuple(task_ranges),
        critical_path=path,
        critical_path_share=path_count / draws,
        agent_cap=agent_cap,
        effective_parallelism=None if bucket is None else min(bucket.median, float(cap)),
        parallelism_sessions=0 if bucket is None else len(bucket.values),
        throughput_bound_share=bound / draws,
        method=model.method.name,
        size_used="size" in model.path,
        rows_used=model.rows_used,
        rows_excluded=model.rows_excluded,
        draws=draws,
        seed=seed,
        warnings=tuple(notes),
        human=human or HumanPart(),
        outcomes=model.outcomes,
        model_lines=model_lines,
        agent_cap_used=cap if boundary else None,
        rows_first_week=model.first_week,
        rows_last_week=model.last_week,
        model_last_week={
            name: model.model_last_week.get(name)
            for name in dict.fromkeys(task.model for task in tasks)
            if name is not None
        },
    )
    return plan, totals


def cell_distribution(
    model: Model, query: Mapping[str, str | None], draws: int, rng: random.Random
) -> list[float]:
    """Simulated durations for one task in a new session, sorted."""
    cell = model.locate(query)
    effects = model.session_effects
    shared = rng.choices(effects, k=draws) if effects else [0.0] * draws
    noise = cell.pool.draw(rng, draws)
    spread = math.sqrt(cell.v)
    return sorted(
        _clamped_exp(cell.mu + rng.gauss(0.0, spread) + b + e)
        for b, e in zip(shared, noise, strict=True)
    )


def cell_quantiles(
    model: Model, query: Mapping[str, str | None], draws: int, rng: random.Random
) -> tuple[float, float, float]:
    """P50/P80/P90 for one task in a new session. Used by the backtest."""
    values = cell_distribution(model, query, draws, rng)
    p50, p80, p90 = (quantile(values, q) for q in QUANTILES)
    return p50, p80, p90


def tasks_from_json(document: Any, use_risk: bool = False) -> tuple[list[Task], int]:
    """Validate a plan document. Errors name the problem, never the document's text.

    A task's risk is looked up as written only where the rows can record that kind at that risk;
    any other value, and an omitted one, takes the kind's recorded risk. `use_risk=True` keeps
    every written value. The rule lives here, at the plan boundary, never in `fit` or `locate`.

    A model is looked up under its public family, as rows store it, when the written string has
    one; a string with no known family is looked up as written. Plan boundary only, like risk."""
    from agentpace import ingest, schema

    if not isinstance(document, dict) or not isinstance(document.get("tasks"), list):
        raise ValueError('a plan is an object with a "tasks" list')
    cap = document.get("agent_cap", 1)
    if not isinstance(cap, int) or isinstance(cap, bool) or cap < 1:
        raise ValueError("agent_cap must be a positive integer")
    plan_model = document.get("model")
    if plan_model is not None and not isinstance(plan_model, str):
        raise ValueError("model must be a string")
    tasks = []
    for position, item in enumerate(document["tasks"]):
        where = f"task #{position + 1}"
        if not isinstance(item, dict) or not isinstance(item.get("id"), (str, int)):
            raise ValueError(f"{where}: needs an id")
        kind = item.get("kind")
        if kind not in schema.enum("task_kind"):
            raise ValueError(f"{where}: kind must be one of {schema.enum('task_kind')}")
        given = item.get("risk")
        if given is not None and given not in schema.enum("risk"):
            raise ValueError(f"{where}: risk must be one of {schema.enum('risk')}")
        risk = given if (use_risk and given is not None) else classify.recorded_risk(kind, given)
        size = item.get("size")
        if size is not None and size not in schema.enum("size"):
            raise ValueError(f"{where}: size must be one of {schema.enum('size')}")
        dependencies = item.get("depends_on", [])
        if not isinstance(dependencies, list):
            raise ValueError(f"{where}: depends_on must be a list")
        model = item.get("model")
        if model is not None and not isinstance(model, str):
            raise ValueError(f"{where}: model must be a string")
        written = item.get("model", plan_model)
        family = None if written is None else ingest.normalize_model(written)
        as_family = family is not None and family not in ("other", written)
        tasks.append(
            Task(
                id=str(item["id"]),
                kind=kind,
                risk=risk,
                size=size,
                model=family if as_family else written,
                depends_on=tuple(str(dependency) for dependency in dependencies),
                risk_given=given,
                model_as_family=as_family,
                model_written=written,
            )
        )
    return tasks, cap
