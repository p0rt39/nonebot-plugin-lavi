"""The ``/lavi`` and ``/lavireview`` handlers, independent of NoneBot matchers."""

import logging
from uuid import UUID, uuid4
from dataclasses import dataclass

from .config import TextConfig
from .render import (
    render_answer,
    render_details,
    render_review_details,
    render_review_summary,
)
from .storage import HistoryStore, DuplicateRecordId, HistoryUnavailable
from .decision import decide, parse_invocation
from .protocol import (
    Decision,
    Selector,
    Algorithm,
    DecisionRecord,
    DecisionContext,
    capture_context,
)
from .selector import build_selector
from .decider_algorithms import ALGORITHMS

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class DecisionReply:
    """A concise first message plus optional detail text for a forward."""

    summary: str
    details: str | None = None


def _record_for(
    record_id: UUID,
    context: DecisionContext,
    decision: Decision,
) -> DecisionRecord:
    round_algorithms = (
        decision.round_algorithms if len(decision.used_algorithms) >= 2 else None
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
        round_algorithms=round_algorithms,
    )


async def handle_lavi(
    arguments: str,
    *,
    history: HistoryStore,
    selector: Selector,
    detailed: bool = False,
    text: TextConfig | None = None,
) -> DecisionReply:
    """Resolve an optional per-command algorithm, decide, and persist the result."""
    text = text or TextConfig()
    request = parse_invocation(
        arguments,
        default_options=(text.affirmative, text.negative),
    )
    if request.algorithm is not None:
        selector = build_selector(name=request.algorithm)

    context = capture_context()
    decision = decide(
        request.options,
        context=context,
        selector=selector,
        trace=detailed,
    )
    record = _record_for(uuid4(), context, decision)
    notice: str | None = None
    if history.limit <= 0:
        notice = text.history_disabled_decision
    else:
        while True:
            try:
                await history.append(record)
            except DuplicateRecordId:
                record = _record_for(uuid4(), context, decision)
                continue
            except HistoryUnavailable:
                logger.warning("LaVI could not persist a decision record")
                notice = text.history_write_failed
            break

    lines = [
        render_answer(
            decision.answer,
            decider=decision.decider_label,
            text=text,
        ),
        text.record_id.format(record_id=str(record.record_id)),
    ]
    if notice is not None:
        lines.append(notice)
    details = (
        render_details(
            operator_count=decision.operator_count,
            steps=decision.steps,
            text=text,
        )
        if detailed
        else None
    )
    return DecisionReply(summary="\n".join(lines), details=details)


def _parse_record_id(arguments: str) -> UUID | None:
    candidate = arguments.strip()
    if not candidate or any(character.isspace() for character in candidate):
        return None
    try:
        parsed = UUID(candidate)
    except ValueError:
        return None
    if parsed.version != 4 or str(parsed) != candidate.lower():
        return None
    return parsed


def _find_algorithm(name: str, version: int) -> Algorithm | None:
    for algorithm in ALGORITHMS:
        if algorithm.name == name and algorithm.version == version:
            return algorithm
    return None


def _resolve_record_algorithms(
    record: DecisionRecord,
) -> tuple[Algorithm, ...] | None:
    if record.round_algorithms is None:
        algorithm = _find_algorithm(record.algorithm, record.algorithm_version)
        if algorithm is None:
            return None
        return (algorithm,)
    resolved: list[Algorithm] = []
    for use in record.round_algorithms:
        algorithm = _find_algorithm(use.name, use.version)
        if algorithm is None:
            return None
        resolved.append(algorithm)
    return tuple(resolved)


def _recorded_algorithms_match(record: DecisionRecord, replay: Decision) -> bool:
    if record.round_algorithms is None:
        return True
    return [(use.name, use.version) for use in replay.round_algorithms] == [
        (use.name, use.version) for use in record.round_algorithms
    ]


def _review_reply(
    record: DecisionRecord,
    *,
    replay: Decision | None,
    status: str,
    text: TextConfig,
) -> DecisionReply:
    return DecisionReply(
        summary=render_review_summary(record, status=status, text=text),
        details=render_review_details(record, replay=replay, text=text),
    )


async def handle_review(
    arguments: str,
    *,
    history: HistoryStore,
    text: TextConfig | None = None,
) -> DecisionReply:
    """Look up one record by full ID and replay it without sampling again."""
    text = text or TextConfig()
    record_id = _parse_record_id(arguments)
    if record_id is None:
        return DecisionReply(summary=text.review_usage)
    if history.limit <= 0:
        return DecisionReply(summary=text.history_disabled)
    try:
        record = await history.get(record_id)
    except HistoryUnavailable:
        logger.warning("LaVI could not read the decision history")
        return DecisionReply(summary=text.history_unavailable)
    if record is None:
        return DecisionReply(summary=text.record_missing)

    resolved = _resolve_record_algorithms(record)
    if resolved is None:
        return _review_reply(
            record,
            replay=None,
            status=text.review_version_unavailable,
            text=text,
        )
    if record.round_algorithms is None:
        fixed: Algorithm | None = resolved[0]
        algorithms: tuple[Algorithm, ...] = ()
    else:
        fixed = None
        algorithms = resolved
    selected_count = 0

    def selector(_context: DecisionContext) -> Algorithm:
        nonlocal selected_count
        if fixed is not None:
            return fixed
        if selected_count >= len(algorithms):
            raise RuntimeError("replay exceeded recorded rounds")
        chosen = algorithms[selected_count]
        selected_count += 1
        return chosen

    try:
        replay = decide(
            record.options,
            context=record.context,
            selector=selector,
            trace=True,
        )
    except Exception:
        logger.warning(
            "LaVI could not replay algorithm %s v%s",
            record.algorithm,
            record.algorithm_version,
        )
        return _review_reply(
            record,
            replay=None,
            status=text.review_failed,
            text=text,
        )

    matched = (
        replay.winner_index == record.winning_index
        and replay.operator_count == record.operator_count
        and _recorded_algorithms_match(record, replay)
    )
    return _review_reply(
        record,
        replay=replay,
        status=text.review_match if matched else text.review_mismatch,
        text=text,
    )
