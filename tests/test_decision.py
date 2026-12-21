"""Observable behavior of the multi-candidate decision skeleton."""

import os
from typing import TYPE_CHECKING
from datetime import datetime, timezone, timedelta
from collections.abc import Callable

import pytest

if TYPE_CHECKING:
    from nonebot_plugin_lavi.protocol import (
        Algorithm,
        Calculator,
        Explanation,
        DecisionContext,
    )

_TIMESTAMP = datetime(2024, 5, 6, 7, 8, 9, tzinfo=timezone.utc)


def _context(pid: int = 10) -> "DecisionContext":
    from nonebot_plugin_lavi.protocol import DecisionContext

    return DecisionContext(timestamp=_TIMESTAMP, pid=pid)


def _constant(value: bool) -> "Calculator":
    def calculator(_: "DecisionContext") -> bool:
        return value

    return calculator


def _algorithm_with(
    calculator: "Calculator",
    *,
    name: str = "test",
    display_name: str | None = None,
    explain: "Callable[[DecisionContext], Explanation] | None" = None,
) -> "Algorithm":
    from nonebot_plugin_lavi.protocol import Algorithm

    return Algorithm(
        name=name,
        version=1,
        weight=1,
        calculate=calculator,
        display_name=display_name,
        explain=explain,
    )


def _algorithm(value: bool, *, name: str = "test") -> "Algorithm":
    return _algorithm_with(_constant(value), name=name)


class _ScriptedDecider:
    """Record each received context and answer calls from a script."""

    def __init__(
        self,
        answers: tuple[bool, ...],
        *,
        name: str = "test",
        display_name: str | None = None,
        operator_counts: tuple[int, ...] = (),
        step_lists: tuple[tuple[str, ...], ...] = (),
        with_explain: bool = False,
    ) -> None:
        self._answers = iter(answers)
        self._name = name
        self._display_name = display_name
        self._operator_counts = operator_counts
        self._step_lists = step_lists
        self._with_explain = with_explain
        self._position = 0
        self.calls: list["DecisionContext"] = []
        self.calculations: list["DecisionContext"] = []
        self.explanations: list["DecisionContext"] = []

    def _result(self, context: "DecisionContext") -> tuple[bool, tuple[str, ...]]:
        from nonebot_plugin_lavi.protocol import derive_algorithm_bits

        position = self._position
        self._position += 1
        if position < len(self._operator_counts):
            count = self._operator_counts[position]
            if count:
                derive_algorithm_bits(
                    context,
                    name=self._name,
                    version=1,
                    stage=f"call-{position + 1}",
                    count=count,
                )
        answer = next(self._answers)
        steps = self._step_lists[position] if position < len(self._step_lists) else ()
        return answer, steps

    def calculate(self, context: "DecisionContext") -> bool:
        self.calculations.append(context)
        self.calls.append(context)
        answer, _ = self._result(context)
        return answer

    def explain(self, context: "DecisionContext") -> "Explanation":
        from nonebot_plugin_lavi.protocol import Explanation

        self.explanations.append(context)
        self.calls.append(context)
        answer, steps = self._result(context)
        return Explanation(answer, steps)

    def algorithm(self) -> "Algorithm":
        from nonebot_plugin_lavi.protocol import Algorithm

        return Algorithm(
            name=self._name,
            version=1,
            weight=1,
            calculate=self.calculate,
            display_name=self._display_name,
            explain=self.explain if self._with_explain else None,
        )


@pytest.mark.parametrize(("value", "expected"), [(True, "是"), (False, "否")])
def test_yes_no_options_return_corresponding_reply(value: bool, expected: str) -> None:
    from nonebot_plugin_lavi.decision import decide

    result = decide(
        ("是", "否"), context=_context(), selector=lambda _: _algorithm(value)
    )

    assert result.answer == expected
    assert result.winner_index == (0 if value else 1)
    assert result.options == ("是", "否")


def test_two_candidates_are_replied_verbatim() -> None:
    from nonebot_plugin_lavi.decision import decide

    context = _context()
    options = ("Earl-Grey", "咖啡！")

    yes = decide(options, context=context, selector=lambda _: _algorithm(True))
    no = decide(options, context=context, selector=lambda _: _algorithm(False))

    assert yes.answer == "Earl-Grey"
    assert yes.winner_index == 0
    assert no.answer == "咖啡！"
    assert no.winner_index == 1
    assert yes.options == options
    assert no.options == options


def test_repeated_candidates_keep_winner_index_distinguishable() -> None:
    from nonebot_plugin_lavi.decision import decide

    context = _context()
    options = ("茶", "茶")

    yes = decide(options, context=context, selector=lambda _: _algorithm(True))
    no = decide(options, context=context, selector=lambda _: _algorithm(False))

    assert yes.answer == "茶"
    assert no.answer == "茶"
    assert yes.options == options
    assert yes.winner_index == 0
    assert no.winner_index == 1


@pytest.mark.parametrize(
    ("arguments", "algorithm", "options"),
    [
        ("", None, ("是", "否")),
        ("   ", None, ("是", "否")),
        ("\t\n", None, ("是", "否")),
        ("trial", "trial", ("是", "否")),
        ("random", "random", ("是", "否")),
        ("missing", None, ("是", "否")),
        ("红茶 咖啡", None, ("红茶", "咖啡")),
        ("missing 咖啡", None, ("missing", "咖啡")),
        ("trial 咖啡", "trial", ("是", "否")),
        ("random 咖啡", "random", ("是", "否")),
        ("trial random", "trial", ("是", "否")),
        ("trial 红茶 咖啡", "trial", ("红茶", "咖啡")),
        ("trial 红茶 咖啡 加奶", "trial", ("红茶", "咖啡", "加奶")),
        ("missing 红茶 咖啡", None, ("missing", "红茶", "咖啡")),
        ("红茶 咖啡 加奶", None, ("红茶", "咖啡", "加奶")),
        ("  Earl-Grey　咖啡！  加奶 ", None, ("Earl-Grey", "咖啡！", "加奶")),
        ("茶\t茶 茶", None, ("茶", "茶", "茶")),
    ],
)
def test_parse_invocation_rules(
    arguments: str,
    algorithm: str | None,
    options: tuple[str, ...],
) -> None:
    from nonebot_plugin_lavi.decision import ParsedInvocation, parse_invocation

    invocation = parse_invocation(arguments)

    assert invocation == ParsedInvocation(algorithm=algorithm, options=options)


def test_parse_invocation_uses_custom_default_options() -> None:
    from nonebot_plugin_lavi.decision import ParsedInvocation, parse_invocation

    defaults = ("好", "不好")

    assert parse_invocation("", default_options=defaults) == ParsedInvocation(
        None, defaults
    )
    assert parse_invocation("missing", default_options=defaults) == ParsedInvocation(
        None, defaults
    )
    assert parse_invocation("trial 咖啡", default_options=defaults) == ParsedInvocation(
        "trial", defaults
    )
    assert parse_invocation(
        "trial 红茶 咖啡", default_options=defaults
    ) == ParsedInvocation("trial", ("红茶", "咖啡"))
    assert parse_invocation("红茶 咖啡", default_options=defaults) == ParsedInvocation(
        None, ("红茶", "咖啡")
    )


def test_decision_uses_configured_reply_words() -> None:
    from nonebot_plugin_lavi.decision import decide

    result = decide(
        ("好", "不好"),
        context=_context(),
        selector=lambda _: _algorithm(False),
    )

    assert result.answer == "不好"
    assert result.options == ("好", "不好")
    assert result.winner_index == 1


def test_selector_picks_one_algorithm_for_the_shared_context() -> None:
    from nonebot_plugin_lavi.decision import decide

    def run(pid: int) -> str:
        context = _context(pid)
        selected: list["DecisionContext"] = []
        yes_calls: list["DecisionContext"] = []
        no_calls: list["DecisionContext"] = []

        def acknowledge(received: "DecisionContext") -> bool:
            yes_calls.append(received)
            return True

        def reject(received: "DecisionContext") -> bool:
            no_calls.append(received)
            return False

        def selector(received: "DecisionContext") -> "Algorithm":
            selected.append(received)
            calculator = acknowledge if received.pid % 2 == 0 else reject
            return _algorithm_with(calculator)

        result = decide(("红茶", "咖啡"), context=context, selector=selector)

        assert len(selected) == 1
        assert selected[0] is context
        chosen_calls = yes_calls if pid % 2 == 0 else no_calls
        other_calls = no_calls if pid % 2 == 0 else yes_calls
        assert len(chosen_calls) == 1
        assert chosen_calls[0] is context
        assert other_calls == []
        return result.answer

    assert run(10) == "红茶"
    assert run(11) == "咖啡"


def test_decision_reports_algorithm_and_algorithm_operator_count() -> None:
    from nonebot_plugin_lavi.decision import decide
    from nonebot_plugin_lavi.protocol import derive_algorithm_bits
    from nonebot_plugin_lavi.selector import derive_operators

    context = _context()

    def calculate(received: "DecisionContext") -> bool:
        derive_algorithm_bits(
            received,
            name="probe",
            version=1,
            stage="marks",
            count=5,
        )
        return True

    algorithm = _algorithm_with(calculate, name="probe")

    def selector(received: "DecisionContext") -> "Algorithm":
        derive_operators(received)
        return algorithm

    result = decide(("红茶", "咖啡"), context=context, selector=selector)

    assert result.answer == "红茶"
    assert result.winner_index == 0
    assert result.options == ("红茶", "咖啡")
    assert result.algorithm == "probe"
    assert result.algorithm_version == 1
    assert result.display_name == "probe"
    assert result.operator_count == 5


def test_decision_keeps_stable_name_and_uses_display_name_for_replies() -> None:
    from nonebot_plugin_lavi.decision import decide

    algorithm = _algorithm_with(
        _constant(True),
        name="probe",
        display_name="探测",
    )

    result = decide(("红茶", "咖啡"), context=_context(), selector=lambda _: algorithm)

    assert result.algorithm == "probe"
    assert result.display_name == "探测"


def test_trace_uses_the_explanation_without_calling_calculate() -> None:
    from nonebot_plugin_lavi.decision import decide
    from nonebot_plugin_lavi.protocol import Explanation, derive_algorithm_bits

    context = _context()
    calculate_calls: list["DecisionContext"] = []
    explain_calls: list["DecisionContext"] = []

    def calculate(received: "DecisionContext") -> bool:
        calculate_calls.append(received)
        return False

    def explain(received: "DecisionContext") -> "Explanation":
        explain_calls.append(received)
        derive_algorithm_bits(
            received,
            name="probe",
            version=1,
            stage="marks",
            count=3,
        )
        return Explanation(True, ("step one", "step two"))

    algorithm = _algorithm_with(calculate, name="probe", explain=explain)

    traced = decide(
        ("红茶", "咖啡"),
        context=context,
        selector=lambda _: algorithm,
        trace=True,
    )

    assert traced.answer == "红茶"
    assert traced.winner_index == 0
    assert traced.steps == ("step one", "step two")
    assert traced.operator_count == 3
    assert traced.display_name == "probe"
    assert calculate_calls == []
    assert explain_calls == [context]

    untraced = decide(
        ("红茶", "咖啡"),
        context=context,
        selector=lambda _: algorithm,
        trace=False,
    )

    assert untraced.answer == "咖啡"
    assert untraced.winner_index == 1
    assert untraced.steps == ()
    assert calculate_calls == [context]
    assert explain_calls == [context]


def test_capture_context_samples_process_and_utc_time() -> None:
    from nonebot_plugin_lavi.protocol import capture_context

    context = capture_context()

    assert context.pid == os.getpid()
    assert context.timestamp.utcoffset() == timedelta(0)
    assert all(
        0 <= nonce < 1 << 64
        for nonce in (context.nonce1, context.nonce2, context.nonce3)
    )


def test_calculator_error_propagates() -> None:
    from nonebot_plugin_lavi.decision import decide

    def fail(_: "DecisionContext") -> bool:
        raise ValueError("calculator failed")

    algorithm = _algorithm_with(fail)

    with pytest.raises(ValueError, match="calculator failed"):
        decide(("红茶", "咖啡"), context=_context(), selector=lambda _: algorithm)


def test_explain_error_propagates() -> None:
    from nonebot_plugin_lavi.decision import decide

    def fail(_: "DecisionContext") -> "Explanation":
        raise ValueError("explain failed")

    algorithm = _algorithm_with(_constant(False), explain=fail)

    with pytest.raises(ValueError, match="explain failed"):
        decide(
            ("红茶", "咖啡"),
            context=_context(),
            selector=lambda _: algorithm,
            trace=True,
        )


def test_selector_error_propagates() -> None:
    from nonebot_plugin_lavi.decision import decide

    def fail(_: "DecisionContext") -> "Algorithm":
        raise ValueError("selector failed")

    with pytest.raises(ValueError, match="selector failed"):
        decide(("红茶", "咖啡"), context=_context(), selector=fail)


@pytest.mark.parametrize("options", [(), ("只有一项",)])
def test_decide_requires_at_least_two_options(options: tuple[str, ...]) -> None:
    from nonebot_plugin_lavi.decision import decide

    with pytest.raises(ValueError, match="at least two options are required"):
        decide(options, context=_context(), selector=lambda _: _algorithm(True))


@pytest.mark.parametrize(
    ("options", "winner_index", "match"),
    [
        (("只有一项",), 0, "at least two options are required"),
        (("A", "B"), 2, "winner_index"),
        (("A", "B"), -1, "winner_index"),
    ],
)
def test_decision_rejects_invalid_options_and_winner_index(
    options: tuple[str, ...],
    winner_index: int,
    match: str,
) -> None:
    from nonebot_plugin_lavi.protocol import Decision

    with pytest.raises(ValueError, match=match):
        Decision(
            options=options,
            winner_index=winner_index,
            algorithm="probe",
            algorithm_version=1,
            display_name="探测",
            operator_count=0,
        )


@pytest.mark.parametrize(
    ("options", "answers", "expected_winner", "expected_calls", "expected_banners"),
    [
        (
            ("A", "B", "C"),
            (True, True),
            0,
            2,
            (
                "第 1 次裁决：前半组「A / B」 vs 后半组「B / C」→ 前半组",
                "第 2 次裁决：「A」 vs 「B」→ 「A」",
            ),
        ),
        (
            ("A", "B", "C"),
            (False, True),
            1,
            2,
            (
                "第 1 次裁决：前半组「A / B」 vs 后半组「B / C」→ 后半组",
                "第 2 次裁决：「B」 vs 「C」→ 「B」",
            ),
        ),
        (
            ("A", "B", "C", "D"),
            (True, False),
            1,
            2,
            (
                "第 1 次裁决：前半组「A / B」 vs 后半组「C / D」→ 前半组",
                "第 2 次裁决：「A」 vs 「B」→ 「B」",
            ),
        ),
        (
            ("A", "B", "C", "D"),
            (False, True),
            2,
            2,
            (
                "第 1 次裁决：前半组「A / B」 vs 后半组「C / D」→ 后半组",
                "第 2 次裁决：「C」 vs 「D」→ 「C」",
            ),
        ),
        (
            ("A", "B", "C", "D", "E"),
            (True, True, True, True),
            0,
            4,
            (
                "第 1 次裁决：中间项「C」归入前半组",
                "第 2 次裁决：前半组「A / B / C」 vs 后半组「D / E」→ 前半组",
                "第 3 次裁决：前半组「A / B」 vs 后半组「B / C」→ 前半组",
                "第 4 次裁决：「A」 vs 「B」→ 「A」",
            ),
        ),
        (
            ("A", "B", "C", "D", "E"),
            (True, False, True),
            3,
            3,
            (
                "第 1 次裁决：中间项「C」归入前半组",
                "第 2 次裁决：前半组「A / B / C」 vs 后半组「D / E」→ 后半组",
                "第 3 次裁决：「D」 vs 「E」→ 「D」",
            ),
        ),
        (
            ("A", "B", "C", "D", "E"),
            (False, True, True),
            0,
            3,
            (
                "第 1 次裁决：中间项「C」归入后半组",
                "第 2 次裁决：前半组「A / B」 vs 后半组「C / D / E」→ 前半组",
                "第 3 次裁决：「A」 vs 「B」→ 「A」",
            ),
        ),
        (
            ("A", "B", "C", "D", "E"),
            (False, False, False, False),
            4,
            4,
            (
                "第 1 次裁决：中间项「C」归入后半组",
                "第 2 次裁决：前半组「A / B」 vs 后半组「C / D / E」→ 后半组",
                "第 3 次裁决：前半组「C / D」 vs 后半组「D / E」→ 后半组",
                "第 4 次裁决：「D」 vs 「E」→ 「E」",
            ),
        ),
        (
            ("A", "B", "C", "D", "E", "F"),
            (True, True, True),
            0,
            3,
            (
                "第 1 次裁决：前半组「A / B / C」 vs 后半组「D / E / F」→ 前半组",
                "第 2 次裁决：前半组「A / B」 vs 后半组「B / C」→ 前半组",
                "第 3 次裁决：「A」 vs 「B」→ 「A」",
            ),
        ),
        (
            ("A", "B", "C", "D", "E", "F"),
            (False, False, False),
            5,
            3,
            (
                "第 1 次裁决：前半组「A / B / C」 vs 后半组「D / E / F」→ 后半组",
                "第 2 次裁决：前半组「D / E」 vs 后半组「E / F」→ 后半组",
                "第 3 次裁决：「E」 vs 「F」→ 「F」",
            ),
        ),
    ],
)
def test_logic_a_brackets_candidates_with_round_banners(
    options: tuple[str, ...],
    answers: tuple[bool, ...],
    expected_winner: int,
    expected_calls: int,
    expected_banners: tuple[str, ...],
) -> None:
    from nonebot_plugin_lavi.decision import decide

    decider = _ScriptedDecider(answers)
    result = decide(
        options,
        context=_context(),
        selector=lambda _: decider.algorithm(),
        trace=True,
    )

    assert result.options == options
    assert result.winner_index == expected_winner
    assert result.answer == options[expected_winner]
    assert len(decider.calls) == expected_calls
    assert result.steps == expected_banners


def test_trace_false_omits_round_banners_and_algorithm_steps() -> None:
    from nonebot_plugin_lavi.decision import decide

    decider = _ScriptedDecider(
        (True, True),
        step_lists=(("first call",), ("second call",)),
        with_explain=True,
    )
    result = decide(
        ("A", "B", "C"),
        context=_context(),
        selector=lambda _: decider.algorithm(),
        trace=False,
    )

    assert result.winner_index == 0
    assert result.steps == ()
    assert decider.explanations == []
    assert len(decider.calculations) == 2


def test_trace_interleaves_banners_and_explanation_steps() -> None:
    from nonebot_plugin_lavi.decision import decide

    decider = _ScriptedDecider(
        (True, False),
        step_lists=(("call one", "call one detail"), ("call two",)),
        with_explain=True,
    )
    result = decide(
        ("A", "B", "C"),
        context=_context(),
        selector=lambda _: decider.algorithm(),
        trace=True,
    )

    assert result.winner_index == 1
    assert result.steps == (
        "第 1 次裁决：前半组「A / B」 vs 后半组「B / C」→ 前半组",
        "call one",
        "call one detail",
        "第 2 次裁决：「A」 vs 「B」→ 「B」",
        "call two",
    )
    assert decider.calculations == []
    assert len(decider.explanations) == 2


def test_multi_round_calls_use_original_then_derived_contexts() -> None:
    from nonebot_plugin_lavi.decision import decide
    from nonebot_plugin_lavi.protocol import DecisionContext, derive_seed
    from nonebot_plugin_lavi.selector import derive_operators

    context = _context()
    decider = _ScriptedDecider((True, True, True, True))
    selector_calls: list["DecisionContext"] = []

    def selector(received: "DecisionContext") -> "Algorithm":
        selector_calls.append(received)
        derive_operators(received)
        return decider.algorithm()

    result = decide(
        ("A", "B", "C", "D", "E"),
        context=context,
        selector=selector,
    )

    expected_contexts = [context]
    for call_index in range(2, 5):
        expected_contexts.append(
            DecisionContext(
                timestamp=context.timestamp,
                pid=context.pid,
                nonce1=derive_seed(
                    context, purpose=f"decision:call:{call_index}:nonce1"
                ),
                nonce2=derive_seed(
                    context, purpose=f"decision:call:{call_index}:nonce2"
                ),
                nonce3=derive_seed(
                    context, purpose=f"decision:call:{call_index}:nonce3"
                ),
            )
        )
    assert selector_calls[0] is context
    assert selector_calls == expected_contexts
    assert decider.calls[0] is context
    assert decider.calls == expected_contexts
    assert len(decider.calls) == 4
    assert (
        len(
            {
                (received.nonce1, received.nonce2, received.nonce3)
                for received in decider.calls
            }
        )
        == 4
    )
    assert len(result.round_algorithms) == 4
    assert len(result.used_algorithms) == 1
    assert result.used_algorithms[0].name == "test"
    assert result.decider_label == "test"
    assert result.operator_count == 0


def test_selector_is_called_each_round_with_different_algorithms() -> None:
    from nonebot_plugin_lavi.decision import decide
    from nonebot_plugin_lavi.protocol import (
        AlgorithmUse,
        DecisionContext,
        derive_seed,
    )
    from nonebot_plugin_lavi.selector import derive_operators

    context = _context()
    first = _ScriptedDecider(
        (True,),
        name="alpha",
        display_name="甲",
        operator_counts=(2,),
        step_lists=(("alpha step",),),
        with_explain=True,
    )
    second = _ScriptedDecider(
        (False,),
        name="beta",
        display_name="乙",
        operator_counts=(3,),
        step_lists=(("beta step",),),
        with_explain=True,
    )
    deciders = (first, second)
    selector_calls: list["DecisionContext"] = []

    def selector(received: "DecisionContext") -> "Algorithm":
        selector_calls.append(received)
        derive_operators(received)
        return deciders[len(selector_calls) - 1].algorithm()

    result = decide(
        ("A", "B", "C"),
        context=context,
        selector=selector,
        trace=True,
    )

    expected_second = DecisionContext(
        timestamp=context.timestamp,
        pid=context.pid,
        nonce1=derive_seed(context, purpose="decision:call:2:nonce1"),
        nonce2=derive_seed(context, purpose="decision:call:2:nonce2"),
        nonce3=derive_seed(context, purpose="decision:call:2:nonce3"),
    )
    assert selector_calls[0] is context
    assert selector_calls == [context, expected_second]
    assert first.calls == [context]
    assert second.calls == [expected_second]
    expected_runs = (
        AlgorithmUse(name="alpha", version=1, display_name="甲"),
        AlgorithmUse(name="beta", version=1, display_name="乙"),
    )
    assert result.round_algorithms == expected_runs
    assert result.used_algorithms == expected_runs
    assert result.decider_label == "2 种算法"
    assert result.algorithm == "alpha"
    assert result.algorithm_version == 1
    assert result.display_name == "甲"
    assert result.answer == "B"
    assert result.winner_index == 1
    assert result.operator_count == 5
    assert result.steps == (
        "第 1 次裁决：前半组「A / B」 vs 后半组「B / C」→ 前半组",
        "alpha step",
        "第 2 次裁决：「A」 vs 「B」→ 「B」",
        "beta step",
    )


def test_random_selector_is_invoked_per_round_and_replays_identically() -> None:
    from nonebot_plugin_lavi.decision import decide
    from nonebot_plugin_lavi.protocol import AlgorithmUse
    from nonebot_plugin_lavi.selector import build_selector

    context = _context()
    inner = build_selector(name="random")
    calls: list[tuple["DecisionContext", "Algorithm"]] = []

    def selector(received: "DecisionContext") -> "Algorithm":
        chosen = inner(received)
        calls.append((received, chosen))
        return chosen

    result = decide(
        ("A", "B", "C", "D", "E"),
        context=context,
        selector=selector,
        trace=True,
    )

    assert calls[0][0] is context
    assert len(calls) == len(result.round_algorithms)
    assert len(calls) >= 3
    assert result.round_algorithms == tuple(
        AlgorithmUse(
            name=chosen.name,
            version=chosen.version,
            display_name=chosen.label,
        )
        for _, chosen in calls
    )
    assert len(result.used_algorithms) == len(
        {(chosen.name, chosen.version) for _, chosen in calls}
    )

    replayed = decide(
        ("A", "B", "C", "D", "E"),
        context=context,
        selector=build_selector(name="random"),
        trace=True,
    )
    assert replayed == result


def test_later_round_selector_error_propagates() -> None:
    from nonebot_plugin_lavi.decision import decide

    calls = 0

    def selector(_: "DecisionContext") -> "Algorithm":
        nonlocal calls
        calls += 1
        if calls == 2:
            raise ValueError("second selector failed")
        return _algorithm(True)

    with pytest.raises(ValueError, match="second selector failed"):
        decide(("A", "B", "C"), context=_context(), selector=selector)

    assert calls == 2


def test_decision_requires_primary_fields_to_match_first_round() -> None:
    from nonebot_plugin_lavi.protocol import Decision, AlgorithmUse

    with pytest.raises(ValueError, match="first round"):
        Decision(
            options=("A", "B", "C"),
            winner_index=0,
            algorithm="beta",
            algorithm_version=1,
            display_name="乙",
            operator_count=0,
            round_algorithms=(
                AlgorithmUse(name="alpha", version=1, display_name="甲"),
                AlgorithmUse(name="beta", version=1, display_name="乙"),
            ),
        )


def test_operator_count_sums_each_decider_call_only() -> None:
    from nonebot_plugin_lavi.decision import decide
    from nonebot_plugin_lavi.selector import derive_operators

    context = _context()
    decider = _ScriptedDecider(
        (True, True, True, True),
        operator_counts=(2, 3, 4, 5),
    )

    def selector(received: "DecisionContext") -> "Algorithm":
        derive_operators(received)
        return decider.algorithm()

    result = decide(
        ("A", "B", "C", "D", "E"),
        context=context,
        selector=selector,
        trace=True,
    )

    assert result.operator_count == 14
    assert len(decider.calls) == 4
    assert len(result.used_algorithms) == 1
    assert result.decider_label == "test"


def test_same_context_replays_identically() -> None:
    from nonebot_plugin_lavi.decision import decide
    from nonebot_plugin_lavi.protocol import Explanation, derive_algorithm_bits

    def calculate(received: "DecisionContext") -> bool:
        bits = derive_algorithm_bits(
            received,
            name="probe",
            version=1,
            stage="marks",
            count=1,
        )
        return bits[0] == 1

    def explain(received: "DecisionContext") -> "Explanation":
        bits = derive_algorithm_bits(
            received,
            name="probe",
            version=1,
            stage="marks",
            count=3,
        )
        return Explanation(bits[0] == 1, tuple(f"bit={bit}" for bit in bits))

    algorithm = _algorithm_with(calculate, name="probe", explain=explain)
    context = _context()
    options = ("A", "B", "C", "D", "E")

    first = decide(options, context=context, selector=lambda _: algorithm, trace=True)
    second = decide(options, context=context, selector=lambda _: algorithm, trace=True)

    assert first == second
    assert first.operator_count > 0
    assert first.steps


def test_repeated_text_candidates_keep_original_winner_index() -> None:
    from nonebot_plugin_lavi.decision import decide

    decider = _ScriptedDecider((True, False))
    result = decide(
        ("茶", "茶", "茶"),
        context=_context(),
        selector=lambda _: decider.algorithm(),
        trace=True,
    )

    assert result.options == ("茶", "茶", "茶")
    assert result.answer == "茶"
    assert result.winner_index == 1
    assert result.steps == (
        "第 1 次裁决：前半组「茶 / 茶」 vs 后半组「茶 / 茶」→ 前半组",
        "第 2 次裁决：「茶」 vs 「茶」→ 「茶」",
    )


@pytest.mark.parametrize("size", range(3, 13))
@pytest.mark.parametrize("answer", [True, False])
def test_logic_a_always_ends_in_a_valid_winner(size: int, answer: bool) -> None:
    from nonebot_plugin_lavi.decision import decide

    calls: list["DecisionContext"] = []

    def calculate(received: "DecisionContext") -> bool:
        calls.append(received)
        return answer

    algorithm = _algorithm_with(calculate)
    options = tuple(f"O{index}" for index in range(size))

    result = decide(options, context=_context(), selector=lambda _: algorithm)

    assert 0 <= result.winner_index < size
    assert result.answer == options[result.winner_index]
    assert len(calls) >= 2
    assert len(calls) <= 2 * (size - 1)
