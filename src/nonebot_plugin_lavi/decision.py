"""Parse ``/lavi`` arguments and orchestrate one decision."""

from dataclasses import dataclass
from collections.abc import Callable

from .protocol import (
    Decision,
    Selector,
    AlgorithmUse,
    DecisionContext,
    derive_seed,
    count_operators,
)
from .selector import selectable_algorithm_names

DEFAULT_OPTIONS = ("是", "否")

_Entry = tuple[int, str]


@dataclass(frozen=True, slots=True)
class ParsedInvocation:
    """One ``/lavi`` invocation split into algorithm selector and candidates."""

    algorithm: str | None
    options: tuple[str, ...]


def parse_invocation(
    arguments: str,
    *,
    default_options: tuple[str, str] = DEFAULT_OPTIONS,
) -> ParsedInvocation:
    """Split arguments into an optional algorithm selector and candidates.

    Fields are separated by whitespace; quotes are not interpreted, duplicates
    are kept, and case/punctuation are preserved. An empty invocation or one
    unknown single field keeps ``default_options``. A leading selectable name
    (including ``random``) picks that algorithm; with at most one remaining
    field the default yes/no options are used, otherwise every remaining field
    becomes a candidate. Any other two or more fields are all candidates.
    """
    parts = arguments.split()
    if not parts:
        return ParsedInvocation(algorithm=None, options=default_options)
    if parts[0] in selectable_algorithm_names():
        remaining = parts[1:]
        if len(remaining) <= 1:
            return ParsedInvocation(algorithm=parts[0], options=default_options)
        return ParsedInvocation(algorithm=parts[0], options=tuple(remaining))
    if len(parts) == 1:
        return ParsedInvocation(algorithm=None, options=default_options)
    return ParsedInvocation(algorithm=None, options=tuple(parts))


def _derived_context(context: DecisionContext, call_index: int) -> DecisionContext:
    return DecisionContext(
        timestamp=context.timestamp,
        pid=context.pid,
        nonce1=derive_seed(context, purpose=f"decision:call:{call_index}:nonce1"),
        nonce2=derive_seed(context, purpose=f"decision:call:{call_index}:nonce2"),
        nonce3=derive_seed(context, purpose=f"decision:call:{call_index}:nonce3"),
    )


def _group_banner(
    first_group: tuple[_Entry, ...],
    second_group: tuple[_Entry, ...],
) -> Callable[[int, bool], str]:
    front_text = " / ".join(text for _, text in first_group)
    back_text = " / ".join(text for _, text in second_group)

    def banner(call_index: int, answer: bool) -> str:
        chosen = "前半组" if answer else "后半组"
        return (
            f"第 {call_index} 次裁决：前半组「{front_text}」 vs "
            f"后半组「{back_text}」→ {chosen}"
        )

    return banner


def _center_banner(center: str) -> Callable[[int, bool], str]:
    def banner(call_index: int, answer: bool) -> str:
        destination = "前半组" if answer else "后半组"
        return f"第 {call_index} 次裁决：中间项「{center}」归入{destination}"

    return banner


def _final_banner(active: tuple[_Entry, ...]) -> Callable[[int, bool], str]:
    first = active[0][1]
    second = active[1][1]

    def banner(call_index: int, answer: bool) -> str:
        winner = first if answer else second
        return f"第 {call_index} 次裁决：「{first}」 vs 「{second}」→ 「{winner}」"

    return banner


def _final_winner_index(active: tuple[_Entry, ...], answer: bool) -> int:
    first_entry = active[0]
    second_entry = active[1]
    return first_entry[0] if answer else second_entry[0]


def decide(
    options: tuple[str, ...],
    *,
    context: DecisionContext,
    selector: Selector,
    trace: bool = False,
) -> Decision:
    """Select an algorithm per decider call, evaluate the rounds, and answer.

    ``selector`` is called once per decider call with that call's context: the
    first call receives the original ``context`` and later calls receive
    deterministic sub-contexts derived from it. Fixed selectors therefore keep
    returning the same algorithm, while ``random`` can choose a different
    algorithm each round without new sampling and still replays deterministically.
    ``operator_count`` sums only the 64-bit operators derived by the algorithm
    calls, excluding selector work and sub-context derivation. With three or
    more candidates a logic-A bracket narrows the field to two before the final
    two-way choice; with exactly two candidates a single decider call suffices.
    Errors raised by the selector or algorithm propagate unchanged.
    """
    if len(options) < 2:
        raise ValueError("at least two options are required")

    call_count = 0
    operator_count = 0
    steps: list[str] = []
    round_algorithms: list[AlgorithmUse] = []

    def call_decider(
        make_banner: Callable[[int, bool], str] | None = None,
    ) -> bool:
        nonlocal call_count, operator_count
        call_count += 1
        call_context = (
            context if call_count == 1 else _derived_context(context, call_count)
        )
        algorithm = selector(call_context)
        round_algorithms.append(
            AlgorithmUse(
                name=algorithm.name,
                version=algorithm.version,
                display_name=algorithm.label,
            )
        )
        with count_operators() as tally:
            if trace and algorithm.explain is not None:
                explanation = algorithm.explain(call_context)
                answer = explanation.answer
                call_steps = explanation.steps
            else:
                answer = algorithm.calculate(call_context)
                call_steps = ()
        operator_count += tally.count
        if trace:
            if make_banner is not None:
                steps.append(make_banner(call_count, answer))
            steps.extend(call_steps)
        return answer

    active: tuple[_Entry, ...] = tuple(enumerate(options))
    multi = len(active) >= 3
    while len(active) > 2:
        size = len(active)
        if size == 3:
            first_group = active[:2]
            second_group = active[1:]
            banner = _group_banner(first_group, second_group) if trace else None
            chosen = call_decider(banner)
            active = first_group if chosen else second_group
        elif size % 2 == 1:
            half = size // 2
            front = active[:half]
            center = active[half]
            back = active[half + 1 :]
            banner = _center_banner(center[1]) if trace else None
            joins_front = call_decider(banner)
            if joins_front:
                first_group = (*front, center)
                second_group = back
            else:
                first_group = front
                second_group = (center, *back)
            banner = _group_banner(first_group, second_group) if trace else None
            chosen = call_decider(banner)
            active = first_group if chosen else second_group
        else:
            half = size // 2
            first_group = active[:half]
            second_group = active[half:]
            banner = _group_banner(first_group, second_group) if trace else None
            chosen = call_decider(banner)
            active = first_group if chosen else second_group

    banner = _final_banner(active) if trace and multi else None
    final_answer = call_decider(banner)
    winner_index = _final_winner_index(active, final_answer)
    primary = round_algorithms[0]
    return Decision(
        options=options,
        winner_index=winner_index,
        algorithm=primary.name,
        algorithm_version=primary.version,
        display_name=primary.display_name,
        operator_count=operator_count,
        steps=tuple(steps),
        round_algorithms=tuple(round_algorithms),
    )
