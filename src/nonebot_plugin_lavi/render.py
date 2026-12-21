"""Render decision answers and detailed traces as adapter-safe text."""

from .config import TextConfig
from .protocol import Decision, DecisionRecord

_DEFAULT_TEXT = TextConfig()


def _single_line(text: str) -> str:
    return " ".join(text.split())


def render_answer(
    answer: str,
    *,
    decider: str,
    text: TextConfig = _DEFAULT_TEXT,
) -> str:
    """Return the ritual heading and a clearly labelled result."""
    return "\n".join(
        (
            text.header.format(decider=_single_line(decider)),
            text.result.format(answer=_single_line(answer)),
        )
    )


def render_details(
    *,
    operator_count: int,
    steps: tuple[str, ...] = (),
    text: TextConfig = _DEFAULT_TEXT,
) -> str:
    """Return the detailed block without the concise answer."""
    lines = [text.operator_count.format(operator_count=operator_count)]
    if steps:
        if text.steps_header:
            lines.append(text.steps_header)
        lines.extend(_single_line(step) for step in steps)
    return "\n".join(lines)


def render_detailed(
    answer: str,
    *,
    decider: str,
    operator_count: int,
    steps: tuple[str, ...] = (),
    text: TextConfig = _DEFAULT_TEXT,
) -> str:
    """Separate concise text from the operator count and optional steps."""
    return "\n\n".join(
        (
            render_answer(answer, decider=decider, text=text),
            render_details(
                operator_count=operator_count,
                steps=steps,
                text=text,
            ),
        )
    )


def render_review_summary(
    record: DecisionRecord,
    *,
    status: str,
    text: TextConfig = _DEFAULT_TEXT,
) -> str:
    """Return the record ID, original result and check verdict."""
    index = record.winning_index
    position = index + 1
    answer = record.options[index]
    return "\n".join(
        (
            text.record_id.format(record_id=str(record.record_id)),
            text.record_result.format(
                result=f"第 {position} 项「{_single_line(answer)}」"
            ),
            status,
        )
    )


def render_review_details(
    record: DecisionRecord,
    *,
    replay: Decision | None,
    text: TextConfig = _DEFAULT_TEXT,
) -> str:
    """Return the original metadata and optional replay block.

    ``replay`` is omitted when the recorded algorithm version is unavailable
    or its replay raised.
    """
    options = " / ".join(
        f"{index}「{_single_line(option)}」"
        for index, option in enumerate(record.options, start=1)
    )
    algorithm = _single_line(
        "、".join(
            f"{use.display_name}（{use.name} v{use.version}）"
            for use in record.used_algorithms
        )
    )
    lines = [
        text.record_time.format(timestamp=record.context.timestamp.isoformat()),
        text.record_algorithm.format(algorithm=algorithm),
        text.record_options.format(options=options),
        text.record_count.format(operator_count=record.operator_count),
    ]
    if replay is not None:
        lines.append("")
        lines.append(
            render_detailed(
                replay.answer,
                decider=replay.decider_label,
                operator_count=replay.operator_count,
                steps=replay.steps,
                text=text,
            )
        )
    return "\n".join(lines)
