"""Rendering for decision answers and detailed traces."""


def test_answer_is_rendered_as_ritual_heading_and_result() -> None:
    from nonebot_plugin_lavi.render import render_answer

    assert (
        render_answer("是", decider="大衍")
        == "🔮 决断仪式：「大衍」\n✨ 决断结果：「是」"
    )
    assert (
        render_answer("红茶", decider="地占")
        == "🔮 决断仪式：「地占」\n✨ 决断结果：「红茶」"
    )


def test_answer_whitespace_is_collapsed_within_its_line() -> None:
    from nonebot_plugin_lavi.render import render_answer

    assert (
        render_answer("  红茶\n咖啡  ", decider="宝螺")
        == "🔮 决断仪式：「宝螺」\n✨ 决断结果：「红茶 咖啡」"
    )


def test_answer_text_is_preserved_verbatim_apart_from_whitespace() -> None:
    from nonebot_plugin_lavi.render import render_answer

    assert (
        render_answer("Earl-Grey！", decider="裁判")
        == "🔮 决断仪式：「裁判」\n✨ 决断结果：「Earl-Grey！」"
    )


def test_detailed_reply_separates_concise_and_detail_blocks() -> None:
    from nonebot_plugin_lavi.render import render_detailed

    result = render_detailed("红茶", decider="大衍", operator_count=24)

    assert result == ("🔮 决断仪式：「大衍」\n✨ 决断结果：「红茶」\n\n📊 算子数量：24")
    assert "演算过程" not in result


def test_details_block_excludes_the_concise_answer() -> None:
    from nonebot_plugin_lavi.render import render_details

    result = render_details(
        operator_count=24,
        steps=("初爻：去 5+8+8，余 28，28÷4=7（阳）", "阳爻 3 枚 → 肯定"),
    )

    assert result == (
        "📊 算子数量：24\n"
        "📜 演算过程：\n"
        "初爻：去 5+8+8，余 28，28÷4=7（阳）\n"
        "阳爻 3 枚 → 肯定"
    )
    assert "决断仪式" not in result
    assert "决断结果" not in result


def test_detailed_reply_lists_calculation_steps_under_a_header() -> None:
    from nonebot_plugin_lavi.render import render_detailed

    result = render_detailed(
        "红茶",
        decider="大衍",
        operator_count=24,
        steps=("初爻：去 5+8+8，余 28，28÷4=7（阳）", "阳爻 3 枚 → 肯定"),
    )

    assert result == (
        "🔮 决断仪式：「大衍」\n"
        "✨ 决断结果：「红茶」\n"
        "\n"
        "📊 算子数量：24\n"
        "📜 演算过程：\n"
        "初爻：去 5+8+8，余 28，28÷4=7（阳）\n"
        "阳爻 3 枚 → 肯定"
    )


def test_custom_templates_replace_the_default_copy() -> None:
    from nonebot_plugin_lavi.config import TextConfig
    from nonebot_plugin_lavi.render import render_answer

    text = TextConfig(
        header="🎴 神谕：「{decider}」",
        result="🎯 结果：「{answer}」",
    )

    assert (
        render_answer("  红茶\n咖啡  ", decider="大衍", text=text)
        == "🎴 神谕：「大衍」\n🎯 结果：「红茶 咖啡」"
    )


def test_custom_detailed_labels_and_empty_steps_header() -> None:
    from nonebot_plugin_lavi.config import TextConfig
    from nonebot_plugin_lavi.render import render_detailed

    text = TextConfig(
        operator_count="🧮 {operator_count} 个算子",
        steps_header="",
    )

    result = render_detailed(
        "是",
        decider="裁判",
        operator_count=13,
        steps=("主算子：0x2a", "13 票 → 肯定"),
        text=text,
    )

    assert result == (
        "🔮 决断仪式：「裁判」\n"
        "✨ 决断结果：「是」\n"
        "\n"
        "🧮 13 个算子\n"
        "主算子：0x2a\n"
        "13 票 → 肯定"
    )


def test_doubled_braces_render_literally() -> None:
    from nonebot_plugin_lavi.config import TextConfig
    from nonebot_plugin_lavi.render import render_answer

    text = TextConfig(header="{{LaVI}} 「{decider}」")

    assert (
        render_answer("是", decider="大衍", text=text)
        == "{LaVI} 「大衍」\n✨ 决断结果：「是」"
    )


def _review_record(
    *,
    winner_index: int = 0,
    options: tuple[str, ...] = ("红茶", "咖啡"),
):
    from uuid import UUID
    from datetime import datetime, timezone

    from nonebot_plugin_lavi.protocol import DecisionRecord, DecisionContext

    context = DecisionContext(
        timestamp=datetime(2024, 5, 6, 7, 8, 9, tzinfo=timezone.utc),
        pid=10,
        nonce1=1,
        nonce2=2,
        nonce3=3,
    )
    return DecisionRecord(
        record_id=UUID("00000000-0000-4000-8000-000000000001"),
        context=context,
        options=options,
        algorithm="trial",
        algorithm_version=1,
        display_name="裁判",
        affirmative_wins=winner_index == 0,
        operator_count=13,
        winner_index=winner_index,
    )


def test_review_summary_shows_id_result_and_status() -> None:
    from nonebot_plugin_lavi.render import render_review_summary

    result = render_review_summary(_review_record(), status="复查一致。")

    assert result == (
        "记录 ID：00000000-0000-4000-8000-000000000001\n"
        "原结果：第 1 项「红茶」\n"
        "复查一致。"
    )


def test_review_details_show_metadata_and_replay() -> None:
    from nonebot_plugin_lavi.render import render_review_details
    from nonebot_plugin_lavi.protocol import Decision

    replay = Decision(
        options=("红茶", "咖啡"),
        winner_index=0,
        algorithm="trial",
        algorithm_version=1,
        display_name="裁判",
        operator_count=13,
        steps=("主算子：0x00000001", "肯定票：7/13"),
    )

    result = render_review_details(_review_record(), replay=replay)

    assert result == (
        "决策时间：2024-05-06T07:08:09+00:00\n"
        "原算法：裁判（trial v1）\n"
        "原候选：1「红茶」 / 2「咖啡」\n"
        "原算子数量：13\n"
        "\n"
        "🔮 决断仪式：「裁判」\n"
        "✨ 决断结果：「红茶」\n"
        "\n"
        "📊 算子数量：13\n"
        "📜 演算过程：\n"
        "主算子：0x00000001\n"
        "肯定票：7/13"
    )


def test_review_details_omit_the_replay_block_when_missing() -> None:
    from nonebot_plugin_lavi.render import render_review_details

    result = render_review_details(
        _review_record(winner_index=1),
        replay=None,
    )

    assert result == (
        "决策时间：2024-05-06T07:08:09+00:00\n"
        "原算法：裁判（trial v1）\n"
        "原候选：1「红茶」 / 2「咖啡」\n"
        "原算子数量：13"
    )
    assert "🔮" not in result


def test_review_collapses_dynamic_values_to_one_line() -> None:
    from uuid import UUID
    from datetime import datetime, timezone

    from nonebot_plugin_lavi.render import (
        render_review_details,
        render_review_summary,
    )
    from nonebot_plugin_lavi.protocol import DecisionRecord, DecisionContext

    context = DecisionContext(
        timestamp=datetime(2024, 5, 6, 7, 8, 9, tzinfo=timezone.utc),
        pid=10,
        nonce1=1,
        nonce2=2,
        nonce3=3,
    )
    record = DecisionRecord(
        record_id=UUID("00000000-0000-4000-8000-000000000001"),
        context=context,
        options=("红 茶\n咖啡", " 茶\t茶 "),
        algorithm="trial",
        algorithm_version=1,
        display_name="裁 判",
        affirmative_wins=False,
        operator_count=13,
        winner_index=1,
    )

    summary = render_review_summary(record, status="复查不一致。")
    details = render_review_details(record, replay=None)

    assert "原结果：第 2 项「茶 茶」" in summary
    assert "原算法：裁 判（trial v1）" in details
    assert "原候选：1「红 茶 咖啡」 / 2「茶 茶」" in details


def test_review_uses_custom_record_templates() -> None:
    from nonebot_plugin_lavi.config import TextConfig
    from nonebot_plugin_lavi.render import (
        render_review_details,
        render_review_summary,
    )

    text = TextConfig(
        record_id="ID={record_id}",
        record_time="时间={timestamp}",
        record_algorithm="算法={algorithm}",
        record_options="候选={options}",
        record_result="结果={result}",
        record_count="数量={operator_count}",
    )

    summary = render_review_summary(
        _review_record(),
        status="复查一致。",
        text=text,
    )
    details = render_review_details(_review_record(), replay=None, text=text)

    assert summary == (
        "ID=00000000-0000-4000-8000-000000000001\n结果=第 1 项「红茶」\n复查一致。"
    )
    assert details == (
        "时间=2024-05-06T07:08:09+00:00\n"
        "算法=裁判（trial v1）\n"
        "候选=1「红茶」 / 2「咖啡」\n"
        "数量=13"
    )


def test_review_summary_shows_multi_option_result() -> None:
    from nonebot_plugin_lavi.render import render_review_summary

    record = _review_record(
        winner_index=2,
        options=("红茶", "咖啡", "加奶"),
    )

    result = render_review_summary(record, status="复查一致。")

    assert result == (
        "记录 ID：00000000-0000-4000-8000-000000000001\n"
        "原结果：第 3 项「加奶」\n"
        "复查一致。"
    )


def test_review_details_show_multi_option_candidates_and_rounds() -> None:
    from nonebot_plugin_lavi.render import render_review_details
    from nonebot_plugin_lavi.protocol import Decision

    record = _review_record(
        winner_index=2,
        options=("红茶", "咖啡", "加奶"),
    )
    replay = Decision(
        options=record.options,
        winner_index=2,
        algorithm="trial",
        algorithm_version=1,
        display_name="裁判",
        operator_count=26,
        steps=(
            "第 1 次裁决：前半组「红茶 / 咖啡」 vs 后半组「咖啡 / 加奶」→ 后半组",
            "step one",
            "第 2 次裁决：「咖啡」 vs 「加奶」→ 「加奶」",
            "step two",
        ),
    )

    result = render_review_details(record, replay=replay)

    assert result == (
        "决策时间：2024-05-06T07:08:09+00:00\n"
        "原算法：裁判（trial v1）\n"
        "原候选：1「红茶」 / 2「咖啡」 / 3「加奶」\n"
        "原算子数量：13\n"
        "\n"
        "🔮 决断仪式：「裁判」\n"
        "✨ 决断结果：「加奶」\n"
        "\n"
        "📊 算子数量：26\n"
        "📜 演算过程：\n"
        "第 1 次裁决：前半组「红茶 / 咖啡」 vs 后半组「咖啡 / 加奶」→ 后半组\n"
        "step one\n"
        "第 2 次裁决：「咖啡」 vs 「加奶」→ 「加奶」\n"
        "step two"
    )


def test_review_details_show_multiple_algorithms_and_count_header() -> None:
    from uuid import UUID
    from datetime import datetime, timezone

    from nonebot_plugin_lavi.render import render_review_details
    from nonebot_plugin_lavi.protocol import (
        Decision,
        AlgorithmUse,
        DecisionRecord,
        DecisionContext,
    )

    context = DecisionContext(
        timestamp=datetime(2024, 5, 6, 7, 8, 9, tzinfo=timezone.utc),
        pid=10,
        nonce1=1,
        nonce2=2,
        nonce3=3,
    )
    runs = (
        AlgorithmUse(name="alpha", version=1, display_name="甲"),
        AlgorithmUse(name="beta", version=1, display_name="乙"),
    )
    record = DecisionRecord(
        record_id=UUID("00000000-0000-4000-8000-000000000001"),
        context=context,
        options=("红茶", "咖啡", "加奶"),
        algorithm="alpha",
        algorithm_version=1,
        display_name="甲",
        affirmative_wins=False,
        operator_count=5,
        winner_index=1,
        round_algorithms=runs,
    )
    replay = Decision(
        options=record.options,
        winner_index=1,
        algorithm="alpha",
        algorithm_version=1,
        display_name="甲",
        operator_count=5,
        steps=(
            "第 1 次裁决：前半组「红茶 / 咖啡」 vs 后半组「咖啡 / 加奶」→ 前半组",
            "alpha step",
            "第 2 次裁决：「红茶」 vs 「咖啡」→ 「咖啡」",
            "beta step",
        ),
        round_algorithms=runs,
    )

    result = render_review_details(record, replay=replay)

    assert result == (
        "决策时间：2024-05-06T07:08:09+00:00\n"
        "原算法：甲（alpha v1）、乙（beta v1）\n"
        "原候选：1「红茶」 / 2「咖啡」 / 3「加奶」\n"
        "原算子数量：5\n"
        "\n"
        "🔮 决断仪式：「2 种算法」\n"
        "✨ 决断结果：「咖啡」\n"
        "\n"
        "📊 算子数量：5\n"
        "📜 演算过程：\n"
        "第 1 次裁决：前半组「红茶 / 咖啡」 vs 后半组「咖啡 / 加奶」→ 前半组\n"
        "alpha step\n"
        "第 2 次裁决：「红茶」 vs 「咖啡」→ 「咖啡」\n"
        "beta step"
    )


def test_review_summary_accepts_legacy_record_without_winner_index() -> None:
    from uuid import UUID
    from datetime import datetime, timezone

    from nonebot_plugin_lavi.render import render_review_summary
    from nonebot_plugin_lavi.protocol import DecisionRecord, DecisionContext

    context = DecisionContext(
        timestamp=datetime(2024, 5, 6, 7, 8, 9, tzinfo=timezone.utc),
        pid=10,
        nonce1=1,
        nonce2=2,
        nonce3=3,
    )
    record = DecisionRecord(
        record_id=UUID("00000000-0000-4000-8000-000000000001"),
        context=context,
        options=("红茶", "咖啡"),
        algorithm="trial",
        algorithm_version=1,
        display_name="裁判",
        affirmative_wins=True,
        operator_count=13,
    )

    assert record.winner_index is None
    assert record.winning_index == 0
    assert render_review_summary(record, status="复查一致。") == (
        "记录 ID：00000000-0000-4000-8000-000000000001\n"
        "原结果：第 1 项「红茶」\n"
        "复查一致。"
    )
