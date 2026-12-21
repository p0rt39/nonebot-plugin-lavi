"""Command-layer field-count handling, record delivery and review."""

import json
from uuid import UUID
from typing import TYPE_CHECKING, Any, NoReturn
from datetime import datetime, timezone

import pytest

if TYPE_CHECKING:
    from pathlib import Path

    from nonebot_plugin_lavi.config import TextConfig
    from nonebot_plugin_lavi.storage import HistoryStore
    from nonebot_plugin_lavi.protocol import (
        Selector,
        Algorithm,
        DecisionRecord,
        DecisionContext,
    )

_TIMESTAMP = datetime(2024, 5, 6, 7, 8, 9, 123456, tzinfo=timezone.utc)
_RECORD_ID = UUID("00000000-0000-4000-8000-000000000001")
_SECOND_ID = UUID("00000000-0000-4000-8000-000000000002")
_ID_A = UUID("00000000-0000-4000-8000-00000000000a")
_ID_B = UUID("00000000-0000-4000-8000-00000000000b")
_ID_C = UUID("00000000-0000-4000-8000-00000000000c")


def _context() -> "DecisionContext":
    from nonebot_plugin_lavi.protocol import DecisionContext

    return DecisionContext(
        timestamp=_TIMESTAMP,
        pid=10,
        nonce1=1,
        nonce2=2,
        nonce3=3,
    )


def _store(tmp_path: "Path", limit: int = 1000) -> "HistoryStore":
    from nonebot_plugin_lavi.storage import HistoryStore

    return HistoryStore(tmp_path, limit)


def _fixed_record_ids(monkeypatch, *record_ids: UUID) -> None:
    import nonebot_plugin_lavi.command as command

    remaining = iter(record_ids)
    monkeypatch.setattr(command, "uuid4", lambda: next(remaining))


def _replace(record: "DecisionRecord", **updates: Any) -> "DecisionRecord":
    from nonebot_plugin_lavi.protocol import DecisionRecord

    fields: dict[str, Any] = {
        "record_id": record.record_id,
        "context": record.context,
        "options": record.options,
        "algorithm": record.algorithm,
        "algorithm_version": record.algorithm_version,
        "display_name": record.display_name,
        "affirmative_wins": record.affirmative_wins,
        "operator_count": record.operator_count,
        "winner_index": record.winner_index,
        "round_algorithms": record.round_algorithms,
    }
    fields.update(updates)
    return DecisionRecord(**fields)


def _trial_record(
    record_id: UUID = _RECORD_ID,
    *,
    arguments: str = "红茶 咖啡",
    text: "TextConfig | None" = None,
) -> "DecisionRecord":
    from nonebot_plugin_lavi.config import TextConfig
    from nonebot_plugin_lavi.decision import decide, parse_invocation
    from nonebot_plugin_lavi.protocol import DecisionRecord
    from nonebot_plugin_lavi.decider_algorithms import ALGORITHMS

    trial = next(algorithm for algorithm in ALGORITHMS if algorithm.name == "trial")
    configured = text or TextConfig()
    context = _context()
    invocation = parse_invocation(
        arguments,
        default_options=(configured.affirmative, configured.negative),
    )
    decision = decide(
        invocation.options,
        context=context,
        selector=lambda _context: trial,
    )
    return DecisionRecord(
        record_id=record_id,
        context=context,
        options=decision.options,
        algorithm=decision.algorithm,
        algorithm_version=decision.algorithm_version,
        display_name=decision.display_name,
        affirmative_wins=decision.winner_index == 0,
        operator_count=decision.operator_count,
        winner_index=decision.winner_index,
    )


def _configured_algorithm(result: bool) -> "Algorithm":
    from nonebot_plugin_lavi.protocol import Algorithm

    return Algorithm(
        name="configured",
        version=1,
        weight=1,
        calculate=lambda _: result,
        display_name="配置",
    )


def _counting_algorithm(result: bool) -> tuple["Algorithm", list["DecisionContext"]]:
    from nonebot_plugin_lavi.protocol import Algorithm

    calls: list["DecisionContext"] = []

    def calculate(context: "DecisionContext") -> bool:
        calls.append(context)
        return result

    algorithm = Algorithm(
        name="configured",
        version=1,
        weight=1,
        calculate=calculate,
        display_name="配置",
    )
    return algorithm, calls


def _configured_selector(result: bool) -> "Selector":
    algorithm = _configured_algorithm(result)
    return lambda _: algorithm


def _stepped_algorithm(
    *,
    name: str,
    display_name: str,
    result: bool,
    operators: int,
    step: str,
) -> "Algorithm":
    from nonebot_plugin_lavi.protocol import (
        Algorithm,
        Explanation,
        derive_algorithm_bits,
    )

    def derive(context: "DecisionContext") -> None:
        if operators:
            derive_algorithm_bits(
                context,
                name=name,
                version=1,
                stage="probe",
                count=operators,
            )

    def calculate(context: "DecisionContext") -> bool:
        derive(context)
        return result

    def explain(context: "DecisionContext") -> "Explanation":
        derive(context)
        return Explanation(result, (step,))

    return Algorithm(
        name=name,
        version=1,
        weight=1,
        calculate=calculate,
        display_name=display_name,
        explain=explain,
    )


def _unused_selector(_: "DecisionContext") -> NoReturn:
    raise AssertionError("configured selector must not be used")


def _fail_context() -> NoReturn:
    raise AssertionError("rejected arguments must not sample a decision context")


def _fail(*_args: object, **_kwargs: object) -> NoReturn:
    raise AssertionError("review must not sample or reselect")


def _reply(body: str, record_id: UUID = _RECORD_ID) -> str:
    return f"{body}\n记录 ID：{record_id}"


@pytest.mark.parametrize("argument", ["missing", "明天会下雨吗？"])
async def test_single_unknown_argument_falls_back_to_configured_selector(
    argument: str, tmp_path, monkeypatch
) -> None:
    import nonebot_plugin_lavi.command as command

    monkeypatch.setattr(command, "capture_context", lambda: _context())
    _fixed_record_ids(monkeypatch, _RECORD_ID)
    store = _store(tmp_path)

    reply = await command.handle_lavi(
        argument,
        history=store,
        selector=_configured_selector(False),
    )

    assert reply.summary == _reply("🔮 决断仪式：「配置」\n✨ 决断结果：「否」")
    record = await store.get(_RECORD_ID)
    assert record is not None
    assert record.options == ("是", "否")
    assert record.affirmative_wins is False
    assert record.winner_index == 1


async def test_single_argument_selects_algorithm(tmp_path, monkeypatch) -> None:
    import nonebot_plugin_lavi.command as command
    from nonebot_plugin_lavi.decider_algorithms import ALGORITHMS

    context = _context()
    monkeypatch.setattr(command, "capture_context", lambda: context)
    _fixed_record_ids(monkeypatch, _RECORD_ID)
    trial = next(algorithm for algorithm in ALGORITHMS if algorithm.name == "trial")
    expected = "是" if trial.calculate(context) else "否"

    reply = await command.handle_lavi(
        "trial",
        history=_store(tmp_path),
        selector=_unused_selector,
    )

    assert reply.summary == _reply(
        f"🔮 决断仪式：「裁判」\n✨ 决断结果：「{expected}」"
    )


async def test_random_is_accepted_as_a_single_argument(tmp_path, monkeypatch) -> None:
    import nonebot_plugin_lavi.command as command
    from nonebot_plugin_lavi.decider_algorithms import ALGORITHMS

    monkeypatch.setattr(command, "capture_context", lambda: _context())
    _fixed_record_ids(monkeypatch, _RECORD_ID)

    reply = await command.handle_lavi(
        "random",
        history=_store(tmp_path),
        selector=_unused_selector,
    )

    assert any(f"「{algorithm.label}」" in reply.summary for algorithm in ALGORITHMS)
    assert reply.summary.endswith(f"记录 ID：{_RECORD_ID}")


async def test_two_arguments_keep_configured_selector_and_candidates(
    tmp_path, monkeypatch
) -> None:
    import nonebot_plugin_lavi.command as command

    monkeypatch.setattr(command, "capture_context", lambda: _context())
    _fixed_record_ids(monkeypatch, _RECORD_ID)
    store = _store(tmp_path)

    reply = await command.handle_lavi(
        "红茶 咖啡",
        history=store,
        selector=_configured_selector(False),
    )

    assert reply.summary == _reply("🔮 决断仪式：「配置」\n✨ 决断结果：「咖啡」")
    record = await store.get(_RECORD_ID)
    assert record is not None
    assert record.options == ("红茶", "咖啡")
    assert record.winner_index == 1


async def test_two_arguments_with_known_algorithm_drop_the_second(
    tmp_path, monkeypatch
) -> None:
    import nonebot_plugin_lavi.command as command
    from nonebot_plugin_lavi.decider_algorithms import ALGORITHMS

    context = _context()
    monkeypatch.setattr(command, "capture_context", lambda: context)
    _fixed_record_ids(monkeypatch, _RECORD_ID)
    trial = next(algorithm for algorithm in ALGORITHMS if algorithm.name == "trial")
    expected = "是" if trial.calculate(context) else "否"
    store = _store(tmp_path)

    reply = await command.handle_lavi(
        "trial 咖啡",
        history=store,
        selector=_unused_selector,
    )

    assert reply.summary == _reply(
        f"🔮 决断仪式：「裁判」\n✨ 决断结果：「{expected}」"
    )
    record = await store.get(_RECORD_ID)
    assert record is not None
    assert record.algorithm == "trial"
    assert record.options == ("是", "否")


async def test_three_arguments_select_algorithm_and_keep_candidates(
    tmp_path, monkeypatch
) -> None:
    import nonebot_plugin_lavi.command as command
    from nonebot_plugin_lavi.decider_algorithms import ALGORITHMS

    context = _context()
    monkeypatch.setattr(command, "capture_context", lambda: context)
    _fixed_record_ids(monkeypatch, _RECORD_ID)
    trial = next(algorithm for algorithm in ALGORITHMS if algorithm.name == "trial")
    expected = "红茶" if trial.calculate(context) else "咖啡"

    reply = await command.handle_lavi(
        "trial 红茶 咖啡",
        history=_store(tmp_path),
        selector=_unused_selector,
    )

    assert reply.summary == _reply(
        f"🔮 决断仪式：「裁判」\n✨ 决断结果：「{expected}」"
    )


async def test_three_candidates_with_unknown_first_use_logic_a(
    tmp_path, monkeypatch
) -> None:
    import nonebot_plugin_lavi.command as command

    context = _context()
    monkeypatch.setattr(command, "capture_context", lambda: context)
    _fixed_record_ids(monkeypatch, _RECORD_ID)
    algorithm, calls = _counting_algorithm(True)
    store = _store(tmp_path)

    reply = await command.handle_lavi(
        "missing 红茶 咖啡",
        history=store,
        selector=lambda _context: algorithm,
    )

    assert reply.summary == _reply("🔮 决断仪式：「配置」\n✨ 决断结果：「missing」")
    assert len(calls) == 2
    assert calls[0] is context
    record = await store.get(_RECORD_ID)
    assert record is not None
    assert record.options == ("missing", "红茶", "咖啡")
    assert record.winner_index == 0
    assert record.affirmative_wins is True


async def test_three_candidates_use_configured_selector_logic_a(
    tmp_path, monkeypatch
) -> None:
    import nonebot_plugin_lavi.command as command

    context = _context()
    monkeypatch.setattr(command, "capture_context", lambda: context)
    _fixed_record_ids(monkeypatch, _RECORD_ID)
    algorithm, calls = _counting_algorithm(False)
    store = _store(tmp_path)

    reply = await command.handle_lavi(
        "红茶 咖啡 加奶",
        history=store,
        selector=lambda _context: algorithm,
    )

    assert reply.summary == _reply("🔮 决断仪式：「配置」\n✨ 决断结果：「加奶」")
    assert len(calls) == 2
    record = await store.get(_RECORD_ID)
    assert record is not None
    assert record.options == ("红茶", "咖啡", "加奶")
    assert record.winner_index == 2
    assert record.affirmative_wins is False


async def test_algorithm_prefix_keeps_remaining_fields_as_candidates(
    tmp_path, monkeypatch
) -> None:
    import nonebot_plugin_lavi.command as command

    context = _context()
    monkeypatch.setattr(command, "capture_context", lambda: context)
    _fixed_record_ids(monkeypatch, _RECORD_ID)
    store = _store(tmp_path)

    reply = await command.handle_lavi(
        "trial random 红茶 咖啡",
        history=store,
        selector=_unused_selector,
    )

    record = await store.get(_RECORD_ID)
    assert record is not None
    assert reply.summary.startswith("🔮 决断仪式：「裁判」")
    assert reply.summary.endswith(f"记录 ID：{_RECORD_ID}")
    assert record.algorithm == "trial"
    assert record.options == ("random", "红茶", "咖啡")
    assert record.operator_count == 26
    assert record.winner_index is not None
    assert 0 <= record.winner_index < len(record.options)
    assert record.affirmative_wins == (record.winner_index == 0)
    assert f"✨ 决断结果：「{record.options[record.winner_index]}」" in reply.summary


async def test_random_prefix_with_one_remaining_field_uses_yes_no(
    tmp_path, monkeypatch
) -> None:
    import nonebot_plugin_lavi.command as command
    from nonebot_plugin_lavi.decider_algorithms import ALGORITHMS

    monkeypatch.setattr(command, "capture_context", lambda: _context())
    _fixed_record_ids(monkeypatch, _RECORD_ID)
    store = _store(tmp_path)

    reply = await command.handle_lavi(
        "random 红茶",
        history=store,
        selector=_unused_selector,
    )

    record = await store.get(_RECORD_ID)
    assert record is not None
    assert record.options == ("是", "否")
    assert record.winner_index in (0, 1)
    assert reply.summary.endswith(f"记录 ID：{_RECORD_ID}")
    assert any(f"「{algorithm.label}」" in reply.summary for algorithm in ALGORITHMS)


async def test_detailed_reply_keeps_details_out_of_the_summary(
    tmp_path, monkeypatch
) -> None:
    import nonebot_plugin_lavi.command as command

    monkeypatch.setattr(command, "capture_context", lambda: _context())
    _fixed_record_ids(monkeypatch, _RECORD_ID)

    reply = await command.handle_lavi(
        "trial 红茶 咖啡",
        history=_store(tmp_path),
        selector=_unused_selector,
        detailed=True,
    )

    assert reply.summary.startswith("🔮 决断仪式：「裁判」")
    assert reply.summary.endswith(f"记录 ID：{_RECORD_ID}")
    assert "📊 算子数量" not in reply.summary
    assert "📜 演算过程" not in reply.summary
    assert reply.details is not None
    assert "📊 算子数量：13" in reply.details
    assert "📜 演算过程：" in reply.details
    assert "次裁决" not in reply.details


async def test_detailed_multi_candidate_reply_shows_rounds_and_total(
    tmp_path, monkeypatch
) -> None:
    import nonebot_plugin_lavi.command as command

    context = _context()
    monkeypatch.setattr(command, "capture_context", lambda: context)
    _fixed_record_ids(monkeypatch, _RECORD_ID)
    store = _store(tmp_path)

    reply = await command.handle_lavi(
        "trial 红茶 咖啡 加奶",
        history=store,
        selector=_unused_selector,
        detailed=True,
    )

    assert "📊 算子数量" not in reply.summary
    assert "📜 演算过程" not in reply.summary
    assert reply.details is not None
    assert "📊 算子数量：26" in reply.details
    assert "📜 演算过程：" in reply.details
    assert (
        "第 1 次裁决：前半组「红茶 / 咖啡」 vs 后半组「咖啡 / 加奶」→ " in reply.details
    )
    assert "第 2 次裁决：" in reply.details
    record = await store.get(_RECORD_ID)
    assert record is not None
    assert record.operator_count == 26
    assert record.options == ("红茶", "咖啡", "加奶")
    assert reply.summary.endswith(f"记录 ID：{_RECORD_ID}")


async def test_single_algorithm_multi_round_record_omits_round_algorithms(
    tmp_path, monkeypatch
) -> None:
    import nonebot_plugin_lavi.command as command

    context = _context()
    monkeypatch.setattr(command, "capture_context", lambda: context)
    _fixed_record_ids(monkeypatch, _RECORD_ID)
    store = _store(tmp_path)

    reply = await command.handle_lavi(
        "红茶 咖啡 加奶",
        history=store,
        selector=_configured_selector(True),
    )

    assert reply.summary == _reply("🔮 决断仪式：「配置」\n✨ 决断结果：「红茶」")
    record = await store.get(_RECORD_ID)
    assert record is not None
    assert record.round_algorithms is None
    assert len(record.used_algorithms) == 1
    assert record.used_algorithms[0].name == "configured"
    raw = json.loads((tmp_path / "history.json").read_text(encoding="utf-8"))
    assert "round_algorithms" not in raw["records"][0]


async def test_mixed_algorithms_per_round_summary_and_review(
    tmp_path, monkeypatch
) -> None:
    import nonebot_plugin_lavi.command as command
    from nonebot_plugin_lavi.protocol import AlgorithmUse

    context = _context()
    monkeypatch.setattr(command, "capture_context", lambda: context)
    _fixed_record_ids(monkeypatch, _RECORD_ID)
    alpha = _stepped_algorithm(
        name="alpha",
        display_name="甲",
        result=True,
        operators=2,
        step="alpha step",
    )
    beta = _stepped_algorithm(
        name="beta",
        display_name="乙",
        result=False,
        operators=3,
        step="beta step",
    )
    algorithms = (alpha, beta)
    selector_calls: list["DecisionContext"] = []

    def selector(received: "DecisionContext") -> "Algorithm":
        selector_calls.append(received)
        return algorithms[len(selector_calls) - 1]

    store = _store(tmp_path)
    reply = await command.handle_lavi(
        "红茶 咖啡 加奶",
        history=store,
        selector=selector,
        detailed=True,
    )

    assert selector_calls[0] is context
    assert len(selector_calls) == 2
    assert reply.summary == _reply("🔮 决断仪式：「2 种算法」\n✨ 决断结果：「咖啡」")
    assert "甲" not in reply.summary
    assert "乙" not in reply.summary
    assert reply.details == (
        "📊 算子数量：5\n"
        "📜 演算过程：\n"
        "第 1 次裁决：前半组「红茶 / 咖啡」 vs 后半组「咖啡 / 加奶」→ 前半组\n"
        "alpha step\n"
        "第 2 次裁决：「红茶」 vs 「咖啡」→ 「咖啡」\n"
        "beta step"
    )
    record = await store.get(_RECORD_ID)
    assert record is not None
    expected_runs = (
        AlgorithmUse(name="alpha", version=1, display_name="甲"),
        AlgorithmUse(name="beta", version=1, display_name="乙"),
    )
    assert record.round_algorithms == expected_runs
    assert record.used_algorithms == expected_runs
    assert record.algorithm == "alpha"
    assert record.algorithm_version == 1
    assert record.display_name == "甲"
    assert record.operator_count == 5
    assert record.winner_index == 1
    raw = json.loads((tmp_path / "history.json").read_text(encoding="utf-8"))
    assert raw["records"][0]["round_algorithms"] == [
        {"name": "alpha", "version": 1, "display_name": "甲"},
        {"name": "beta", "version": 1, "display_name": "乙"},
    ]
    assert raw["records"][0]["algorithm"] == "alpha"
    assert raw["records"][0]["display_name"] == "甲"

    monkeypatch.setattr(command, "ALGORITHMS", (alpha, beta))
    review = await command.handle_review(str(_RECORD_ID), history=store)

    assert review.summary == (
        f"记录 ID：{_RECORD_ID}\n原结果：第 2 项「咖啡」\n复查一致。"
    )
    assert review.details is not None
    assert "原算法：甲（alpha v1）、乙（beta v1）" in review.details
    assert "🔮 决断仪式：「2 种算法」" in review.details
    assert "✨ 决断结果：「咖啡」" in review.details
    assert "📊 算子数量：5" in review.details
    assert "alpha step" in review.details
    assert "beta step" in review.details


async def test_review_detects_round_algorithm_sequence_mismatch(
    tmp_path, monkeypatch
) -> None:
    import nonebot_plugin_lavi.command as command
    from nonebot_plugin_lavi.protocol import AlgorithmUse, DecisionRecord

    alpha = _stepped_algorithm(
        name="alpha",
        display_name="甲",
        result=True,
        operators=2,
        step="alpha step",
    )
    beta = _stepped_algorithm(
        name="beta",
        display_name="乙",
        result=False,
        operators=3,
        step="beta step",
    )
    record = DecisionRecord(
        record_id=_RECORD_ID,
        context=_context(),
        options=("红茶", "咖啡", "加奶"),
        algorithm="alpha",
        algorithm_version=1,
        display_name="甲",
        affirmative_wins=False,
        operator_count=5,
        winner_index=1,
        round_algorithms=(
            AlgorithmUse(name="alpha", version=1, display_name="甲"),
            AlgorithmUse(name="beta", version=1, display_name="乙"),
            AlgorithmUse(name="alpha", version=1, display_name="甲"),
        ),
    )
    store = _store(tmp_path)
    await store.append(record)
    monkeypatch.setattr(command, "ALGORITHMS", (alpha, beta))

    reply = await command.handle_review(str(_RECORD_ID), history=store)

    assert reply.summary == (
        f"记录 ID：{_RECORD_ID}\n原结果：第 2 项「咖啡」\n复查不一致。"
    )
    assert reply.summary.endswith("复查不一致。")


async def test_custom_text_and_reply_words_are_used(tmp_path, monkeypatch) -> None:
    import nonebot_plugin_lavi.command as command
    from nonebot_plugin_lavi.config import TextConfig

    monkeypatch.setattr(command, "capture_context", lambda: _context())
    _fixed_record_ids(monkeypatch, _RECORD_ID)
    text = TextConfig(
        header="🎴 神谕：「{decider}」",
        result="🎯 结果：「{answer}」",
        affirmative="行",
        negative="不行",
        record_id="记录：{record_id}",
    )

    reply = await command.handle_lavi(
        "",
        history=_store(tmp_path),
        selector=_configured_selector(True),
        text=text,
    )

    assert reply.summary == f"🎴 神谕：「配置」\n🎯 结果：「行」\n记录：{_RECORD_ID}"


async def test_history_limit_zero_keeps_the_answer_and_warns(
    tmp_path, monkeypatch
) -> None:
    import nonebot_plugin_lavi.command as command

    monkeypatch.setattr(command, "capture_context", lambda: _context())
    _fixed_record_ids(monkeypatch, _RECORD_ID)
    store = _store(tmp_path, limit=0)

    reply = await command.handle_lavi(
        "红茶 咖啡",
        history=store,
        selector=_configured_selector(True),
    )

    assert (
        reply.summary
        == _reply("🔮 决断仪式：「配置」\n✨ 决断结果：「红茶」")
        + "\n历史记录已关闭，本次决策无法复查。"
    )
    assert not (tmp_path / "history.json").exists()
    assert await store.get(_RECORD_ID) is None


@pytest.mark.parametrize(
    "payload",
    [
        b'{"schema_version": 1, "records": [',
        b'{"schema_version": 2, "records": []}',
    ],
)
async def test_write_failure_keeps_the_answer_and_warns(
    tmp_path, monkeypatch, payload
) -> None:
    import nonebot_plugin_lavi.command as command

    monkeypatch.setattr(command, "capture_context", lambda: _context())
    _fixed_record_ids(monkeypatch, _RECORD_ID)
    path = tmp_path / "history.json"
    path.write_bytes(payload)
    before = path.read_bytes()
    store = _store(tmp_path)

    reply = await command.handle_lavi(
        "红茶 咖啡",
        history=store,
        selector=_configured_selector(True),
    )

    assert reply.summary == (
        "🔮 决断仪式：「配置」\n"
        "✨ 决断结果：「红茶」\n"
        f"记录 ID：{_RECORD_ID}\n"
        "记录未保存，本次决策无法复查。"
    )
    assert path.read_bytes() == before
    history_reply = await command.handle_review(str(_RECORD_ID), history=store)
    assert history_reply.summary == "历史记录暂时不可用，请稍后再试。"


async def test_replace_failure_keeps_the_answer_and_warns(
    tmp_path, monkeypatch
) -> None:
    import nonebot_plugin_lavi.command as command
    from nonebot_plugin_lavi import storage

    monkeypatch.setattr(command, "capture_context", lambda: _context())
    _fixed_record_ids(monkeypatch, _RECORD_ID)
    store = _store(tmp_path)
    await store.append(_trial_record(_ID_A))
    path = tmp_path / "history.json"
    before = path.read_bytes()

    def fail_replace(*_args: object, **_kwargs: object) -> None:
        raise OSError("disk is full")

    monkeypatch.setattr(storage.os, "replace", fail_replace)

    reply = await command.handle_lavi(
        "红茶 咖啡",
        history=store,
        selector=_configured_selector(True),
    )

    assert reply.summary == (
        "🔮 决断仪式：「配置」\n"
        "✨ 决断结果：「红茶」\n"
        f"记录 ID：{_RECORD_ID}\n"
        "记录未保存，本次决策无法复查。"
    )
    assert path.read_bytes() == before
    assert await store.get(_ID_A) is not None


async def test_duplicate_record_id_is_reissued_without_recomputing(
    tmp_path, monkeypatch
) -> None:
    import nonebot_plugin_lavi.command as command

    store = _store(tmp_path)
    await store.append(_trial_record(_RECORD_ID))
    algorithm, calls = _counting_algorithm(True)
    _fixed_record_ids(monkeypatch, _RECORD_ID, _SECOND_ID)
    monkeypatch.setattr(command, "capture_context", lambda: _context())

    reply = await command.handle_lavi(
        "红茶 咖啡",
        history=store,
        selector=lambda _context: algorithm,
    )

    assert reply.summary == _reply(
        "🔮 决断仪式：「配置」\n✨ 决断结果：「红茶」",
        record_id=_SECOND_ID,
    )
    assert calls == [_context()]
    assert await store.get(_RECORD_ID) is not None
    created = await store.get(_SECOND_ID)
    assert created is not None
    assert created.affirmative_wins is True
    assert created.context == _context()


@pytest.mark.parametrize(
    "arguments",
    [
        "",
        "   ",
        "00000000-0000-4000-8000-00000000000",
        f"{_RECORD_ID} {_SECOND_ID}",
        "C:\\records\\00000000-0000-4000-8000-000000000001",
        "00000000-0000-4000-8000-000000000001.txt",
    ],
)
async def test_review_rejects_malformed_identifiers(tmp_path, arguments) -> None:
    import nonebot_plugin_lavi.command as command

    reply = await command.handle_review(arguments, history=_store(tmp_path))

    assert reply.summary == "用法：/lavireview <记录ID>"


async def test_review_reports_a_missing_record(tmp_path) -> None:
    import nonebot_plugin_lavi.command as command

    store = _store(tmp_path)

    reply = await command.handle_review(str(_RECORD_ID), history=store)
    assert reply.summary == "记录不存在或已滚动移除。"
    assert reply.details is None


async def test_review_reports_disabled_history(tmp_path) -> None:
    import nonebot_plugin_lavi.command as command

    store = _store(tmp_path, limit=0)

    reply = await command.handle_review(str(_RECORD_ID), history=store)
    assert reply.summary == "历史记录已关闭。"
    assert reply.details is None


async def test_review_accepts_an_uppercase_identifier(tmp_path, monkeypatch) -> None:
    import nonebot_plugin_lavi.command as command

    store = _store(tmp_path)
    await store.append(_trial_record())
    monkeypatch.setattr(command, "capture_context", _fail)

    reply = await command.handle_review(str(_RECORD_ID).upper(), history=store)

    assert f"记录 ID：{_RECORD_ID}" in reply.summary
    assert reply.summary.endswith("复查一致。")
    assert reply.details is not None
    assert f"决策时间：{_TIMESTAMP.isoformat()}" in reply.details


async def test_review_replays_without_new_sampling_or_reselection(
    tmp_path, monkeypatch
) -> None:
    import nonebot_plugin_lavi.command as command

    store = _store(tmp_path)
    await store.append(_trial_record())
    before = (tmp_path / "history.json").read_bytes()
    monkeypatch.setattr(command, "capture_context", _fail)
    monkeypatch.setattr(command, "build_selector", _fail)
    monkeypatch.setattr(command, "uuid4", _fail)

    reply = await command.handle_review(str(_RECORD_ID), history=store)

    assert f"记录 ID：{_RECORD_ID}" in reply.summary
    assert "复查一致。" in reply.summary
    assert reply.details is not None
    assert f"决策时间：{_TIMESTAMP.isoformat()}" in reply.details
    assert "原算法：裁判（trial v1）" in reply.details
    assert "原候选：1「红茶」 / 2「咖啡」" in reply.details
    assert "原算子数量：13" in reply.details
    assert "📊 算子数量：13" in reply.details
    assert "📜 演算过程：" in reply.details
    assert (tmp_path / "history.json").read_bytes() == before


async def test_review_detects_a_flipped_winner_with_identical_options(
    tmp_path,
) -> None:
    import nonebot_plugin_lavi.command as command

    record = _trial_record(arguments="茶 茶")
    assert record.winner_index is not None
    flipped_index = 1 - record.winner_index
    flipped = _replace(
        record,
        winner_index=flipped_index,
        affirmative_wins=flipped_index == 0,
    )
    store = _store(tmp_path)
    await store.append(flipped)

    reply = await command.handle_review(str(_RECORD_ID), history=store)

    position = flipped_index + 1
    assert f"原结果：第 {position} 项「茶」" in reply.summary
    assert "复查不一致。" in reply.summary
    assert reply.summary.endswith("复查不一致。")


async def test_review_detects_a_flipped_multi_option_winner(tmp_path) -> None:
    import nonebot_plugin_lavi.command as command

    record = _trial_record(arguments="trial 红茶 咖啡 加奶")
    assert record.winner_index is not None
    flipped_index = (record.winner_index + 1) % len(record.options)
    flipped = _replace(
        record,
        winner_index=flipped_index,
        affirmative_wins=flipped_index == 0,
    )
    store = _store(tmp_path)
    await store.append(flipped)

    reply = await command.handle_review(str(_RECORD_ID), history=store)

    assert reply.details is not None
    assert "原候选：1「红茶」 / 2「咖啡」 / 3「加奶」" in reply.details
    assert (
        f"原结果：第 {flipped_index + 1} 项「{flipped.options[flipped_index]}」"
        in reply.summary
    )
    assert reply.summary.endswith("复查不一致。")


async def test_review_detects_an_operator_count_difference(tmp_path) -> None:
    import nonebot_plugin_lavi.command as command

    record = _trial_record()
    modified = _replace(record, operator_count=record.operator_count + 1)
    store = _store(tmp_path)
    await store.append(modified)

    reply = await command.handle_review(str(_RECORD_ID), history=store)

    assert reply.details is not None
    assert f"原算子数量：{modified.operator_count}" in reply.details
    assert "复查不一致。" in reply.summary


async def test_review_shows_the_original_when_the_version_is_gone(
    tmp_path,
) -> None:
    import nonebot_plugin_lavi.command as command

    record = _trial_record()
    stale = _replace(record, algorithm_version=99)
    store = _store(tmp_path)
    await store.append(stale)

    reply = await command.handle_review(str(_RECORD_ID), history=store)

    position = 1 if stale.affirmative_wins else 2
    assert reply.details is not None
    assert "原算法：裁判（trial v99）" in reply.details
    assert f"原结果：第 {position} 项「{stale.options[position - 1]}」" in reply.summary
    assert reply.summary.endswith("无法复算：原算法版本不可用。")
    assert "演算过程" not in reply.details


async def test_review_reports_missing_version_for_one_round_algorithm(
    tmp_path, monkeypatch
) -> None:
    import nonebot_plugin_lavi.command as command
    from nonebot_plugin_lavi.protocol import AlgorithmUse, DecisionRecord

    alpha = _stepped_algorithm(
        name="alpha",
        display_name="甲",
        result=True,
        operators=0,
        step="alpha step",
    )
    record = DecisionRecord(
        record_id=_RECORD_ID,
        context=_context(),
        options=("红茶", "咖啡", "加奶"),
        algorithm="alpha",
        algorithm_version=1,
        display_name="甲",
        affirmative_wins=False,
        operator_count=0,
        winner_index=1,
        round_algorithms=(
            AlgorithmUse(name="alpha", version=1, display_name="甲"),
            AlgorithmUse(name="beta", version=1, display_name="乙"),
        ),
    )
    store = _store(tmp_path)
    await store.append(record)
    monkeypatch.setattr(command, "ALGORITHMS", (alpha,))

    reply = await command.handle_review(str(_RECORD_ID), history=store)

    assert reply.summary == (
        f"记录 ID：{_RECORD_ID}\n原结果：第 2 项「咖啡」\n无法复算：原算法版本不可用。"
    )
    assert reply.details is not None
    assert "原算法：甲（alpha v1）、乙（beta v1）" in reply.details
    assert "原候选：1「红茶」 / 2「咖啡」 / 3「加奶」" in reply.details
    assert "🔮" not in reply.details
    assert "演算过程" not in reply.details


async def test_review_shows_all_candidates_when_version_is_gone(tmp_path) -> None:
    import nonebot_plugin_lavi.command as command

    record = _trial_record(arguments="trial 红茶 咖啡 加奶")
    assert record.winner_index is not None
    stale = _replace(record, algorithm_version=99)
    store = _store(tmp_path)
    await store.append(stale)

    reply = await command.handle_review(str(_RECORD_ID), history=store)

    position = record.winner_index + 1
    assert reply.details is not None
    assert "原算法：裁判（trial v99）" in reply.details
    assert "原候选：1「红茶」 / 2「咖啡」 / 3「加奶」" in reply.details
    assert f"原结果：第 {position} 项「{stale.options[position - 1]}」" in reply.summary
    assert reply.summary.endswith("无法复算：原算法版本不可用。")
    assert "演算过程" not in reply.details


async def test_review_shows_the_original_when_replay_raises(
    tmp_path, monkeypatch
) -> None:
    import nonebot_plugin_lavi.command as command
    from nonebot_plugin_lavi.protocol import Algorithm

    def fail(_context: "DecisionContext") -> bool:
        raise RuntimeError("replay failed")

    broken = Algorithm(name="probe", version=1, weight=1, calculate=fail)
    record = _replace(
        _trial_record(),
        algorithm="probe",
        algorithm_version=1,
        display_name="探测",
    )
    store = _store(tmp_path)
    await store.append(record)
    monkeypatch.setattr(command, "ALGORITHMS", (broken,))

    reply = await command.handle_review(str(_RECORD_ID), history=store)

    position = 1 if record.affirmative_wins else 2
    assert reply.details is not None
    assert "原算法：探测（probe v1）" in reply.details
    result = f"原结果：第 {position} 项「{record.options[position - 1]}」"
    assert result in reply.summary
    assert reply.summary.endswith("复算失败。")
    assert "🔮" not in reply.summary
    assert "🔮" not in reply.details


async def test_review_restores_recorded_options_after_text_changes(
    tmp_path,
) -> None:
    import nonebot_plugin_lavi.command as command
    from nonebot_plugin_lavi.config import TextConfig
    from nonebot_plugin_lavi.decision import decide
    from nonebot_plugin_lavi.protocol import DecisionRecord
    from nonebot_plugin_lavi.decider_algorithms import ALGORITHMS

    trial = next(algorithm for algorithm in ALGORITHMS if algorithm.name == "trial")
    context = _context()
    decision = decide(
        ("行 吧", "不 行"),
        context=context,
        selector=lambda _context: trial,
    )
    record = DecisionRecord(
        record_id=_RECORD_ID,
        context=context,
        options=decision.options,
        algorithm=decision.algorithm,
        algorithm_version=decision.algorithm_version,
        display_name=decision.display_name,
        affirmative_wins=decision.winner_index == 0,
        operator_count=decision.operator_count,
        winner_index=decision.winner_index,
    )
    store = _store(tmp_path)
    await store.append(record)
    changed = TextConfig(affirmative="好", negative="不好")

    reply = await command.handle_review(
        str(_RECORD_ID),
        history=store,
        text=changed,
    )

    position = decision.winner_index + 1
    assert reply.details is not None
    assert "原候选：1「行 吧」 / 2「不 行」" in reply.details
    result = f"原结果：第 {position} 项「{decision.options[position - 1]}」"
    assert result in reply.summary
    assert reply.summary.endswith("复查一致。")


async def test_rolling_limit_removes_the_oldest_review(tmp_path) -> None:
    import nonebot_plugin_lavi.command as command

    store = _store(tmp_path, limit=2)
    await store.append(_trial_record(_ID_A))
    await store.append(_trial_record(_ID_B))
    assert (await command.handle_review(str(_ID_A), history=store)).summary.endswith(
        "复查一致。"
    )

    reopened = _store(tmp_path, limit=2)
    await reopened.append(_trial_record(_ID_C))

    missing = await command.handle_review(str(_ID_A), history=reopened)
    assert missing.summary == "记录不存在或已滚动移除。"
    assert (await command.handle_review(str(_ID_B), history=reopened)).summary.endswith(
        "复查一致。"
    )
    assert (await command.handle_review(str(_ID_C), history=reopened)).summary.endswith(
        "复查一致。"
    )


async def test_lavi_review_arguments_are_two_candidates(tmp_path, monkeypatch) -> None:
    import nonebot_plugin_lavi.command as command

    monkeypatch.setattr(command, "capture_context", lambda: _context())
    _fixed_record_ids(monkeypatch, _RECORD_ID)

    reply = await command.handle_lavi(
        "review 咖啡",
        history=_store(tmp_path),
        selector=_configured_selector(False),
    )

    assert reply.summary == _reply("🔮 决断仪式：「配置」\n✨ 决断结果：「咖啡」")


async def test_history_file_keeps_a_stable_json_shape(tmp_path) -> None:
    store = _store(tmp_path)
    record = _trial_record()
    await store.append(record)

    raw = json.loads((tmp_path / "history.json").read_text(encoding="utf-8"))

    assert set(raw) == {"schema_version", "records"}
    assert set(raw["records"][0]) == {
        "record_id",
        "context",
        "options",
        "algorithm",
        "algorithm_version",
        "display_name",
        "affirmative_wins",
        "operator_count",
        "winner_index",
    }


async def test_review_replays_multi_option_record_consistently(tmp_path) -> None:
    import nonebot_plugin_lavi.command as command

    record = _trial_record(arguments="trial 红茶 咖啡 加奶")
    assert record.winner_index is not None
    store = _store(tmp_path)
    await store.append(record)

    reply = await command.handle_review(str(_RECORD_ID), history=store)

    position = record.winner_index + 1
    assert reply.summary == (
        f"记录 ID：{_RECORD_ID}\n"
        f"原结果：第 {position} 项「{record.options[position - 1]}」\n"
        "复查一致。"
    )
    assert reply.details is not None
    assert "原候选：1「红茶」 / 2「咖啡」 / 3「加奶」" in reply.details
    assert "原算子数量：26" in reply.details
    assert "📊 算子数量：26" in reply.details
    assert (
        "第 1 次裁决：前半组「红茶 / 咖啡」 vs 后半组「咖啡 / 加奶」→ " in reply.details
    )
    assert "第 2 次裁决：" in reply.details


async def test_review_accepts_legacy_record_written_without_winner_index(
    tmp_path, monkeypatch
) -> None:
    import nonebot_plugin_lavi.command as command
    from nonebot_plugin_lavi.protocol import Algorithm, DecisionRecord

    record = DecisionRecord(
        record_id=_RECORD_ID,
        context=_context(),
        options=("红茶", "咖啡"),
        algorithm="probe",
        algorithm_version=1,
        display_name="探测",
        affirmative_wins=True,
        operator_count=0,
    )
    assert record.winner_index is None
    store = _store(tmp_path)
    await store.append(record)
    raw = json.loads((tmp_path / "history.json").read_text(encoding="utf-8"))
    assert "winner_index" not in raw["records"][0]
    constant = Algorithm(
        name="probe",
        version=1,
        weight=1,
        calculate=lambda _context: True,
    )
    monkeypatch.setattr(command, "ALGORITHMS", (constant,))

    reply = await command.handle_review(str(_RECORD_ID), history=store)

    assert reply.summary == (
        f"记录 ID：{_RECORD_ID}\n原结果：第 1 项「红茶」\n复查一致。"
    )
    assert reply.details is not None
    assert "原候选：1「红茶」 / 2「咖啡」" in reply.details
