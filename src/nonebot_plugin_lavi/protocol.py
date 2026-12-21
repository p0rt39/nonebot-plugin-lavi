"""Cross-module data models, seed derivation and bit derivation for LaVI."""

import os
import hashlib
import secrets
from typing import TypeAlias
from datetime import datetime, timezone, timedelta
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from collections.abc import Callable, Iterator

from pydantic import UUID4, Field, BaseModel

try:
    from pydantic import field_validator as _field_validator
except ImportError:  # pragma: no cover - pydantic v1 compatibility
    from pydantic import validator as _field_validator

try:
    from pydantic import model_validator as _model_validator
except ImportError:  # pragma: no cover - pydantic v1 compatibility
    from pydantic import root_validator as _root_validator

    _model_validator = None
else:
    _root_validator = None

OPERATOR_COUNT = 13
OPERATOR_BITS = 64

_CONTEXT_KEYS = frozenset({"timestamp", "pid", "nonce1", "nonce2", "nonce3"})


class DecisionContext(BaseModel):
    """One sampling of runtime state shared by a selector and its calculator.

    ``timestamp`` is timezone-aware UTC, ``pid`` is the process running the
    plugin, and ``nonce1``/``nonce2``/``nonce3`` are three independent 64-bit
    CSPRNG samples. Both layers receive this exact object, so neither captures
    its own sample and the command text never reaches them.
    """

    timestamp: datetime
    pid: int
    nonce1: int = Field(default=0, ge=0, lt=1 << 64)
    nonce2: int = Field(default=0, ge=0, lt=1 << 64)
    nonce3: int = Field(default=0, ge=0, lt=1 << 64)


class AlgorithmUse(BaseModel):
    """Identity of one algorithm chosen for a decider call."""

    name: str = Field(min_length=1)
    version: int = Field(ge=1)
    display_name: str = Field(min_length=1)


def _unique_algorithm_uses(
    uses: tuple[AlgorithmUse, ...],
) -> tuple[AlgorithmUse, ...]:
    seen: set[tuple[str, int]] = set()
    unique: list[AlgorithmUse] = []
    for use in uses:
        identity = (use.name, use.version)
        if identity not in seen:
            seen.add(identity)
            unique.append(use)
    return tuple(unique)


def _validate_record_algorithms(
    round_algorithms: tuple[AlgorithmUse, ...] | None,
    algorithm: str,
    algorithm_version: int,
    display_name: str,
) -> None:
    if round_algorithms is None:
        return
    if len(round_algorithms) < 2:
        raise ValueError("round_algorithms must contain at least two rounds")
    if len({(use.name, use.version) for use in round_algorithms}) < 2:
        raise ValueError("round_algorithms must contain at least two algorithms")
    first = round_algorithms[0]
    if (
        first.name != algorithm
        or first.version != algorithm_version
        or first.display_name != display_name
    ):
        raise ValueError("primary algorithm fields must match the first round")


def _validate_record_winner(
    options: tuple[str, ...],
    winner_index: int | None,
    affirmative_wins: bool,
) -> None:
    if winner_index is None:
        if len(options) != 2:
            raise ValueError(
                "winner_index is required when there are more than two options"
            )
        return
    if not 0 <= winner_index < len(options):
        raise ValueError("winner_index must be within the options range")
    if affirmative_wins != (winner_index == 0):
        raise ValueError("affirmative_wins must match winner_index == 0")


class DecisionRecord(BaseModel):
    """One completed decision as persisted for later review.

    ``context`` must be a complete sampling: all five keys are required and
    its timestamp must be UTC, otherwise a replay would silently derive a
    different result. Event identity, chat text and regenerable steps are
    deliberately excluded.

    ``options`` holds every original candidate in order. New records store the
    winning zero-based ``winner_index`` alongside ``affirmative_wins`` for
    backward compatibility; legacy two-option records without ``winner_index``
    remain readable and expose ``winning_index`` derived from
    ``affirmative_wins``.

    ``round_algorithms`` is absent for single-algorithm decisions (and legacy
    records) and stores the per-call algorithm sequence when two or more
    distinct algorithms were used, so review can replay every round without
    consulting the current random selection strategy. The scalar
    ``algorithm``/``algorithm_version``/``display_name`` fields always describe
    the first round.
    """

    record_id: UUID4
    context: DecisionContext
    options: tuple[str, ...]
    algorithm: str
    algorithm_version: int = Field(ge=1)
    display_name: str
    affirmative_wins: bool
    operator_count: int = Field(ge=0)
    winner_index: int | None = None
    round_algorithms: tuple[AlgorithmUse, ...] | None = None

    @_field_validator("context")
    @classmethod
    def _check_context(cls, value: DecisionContext) -> DecisionContext:
        fields_set = getattr(value, "model_fields_set", None)
        if fields_set is None:
            fields_set = value.__fields_set__
        missing = _CONTEXT_KEYS - set(fields_set)
        if missing:
            raise ValueError(f"context is missing {sorted(missing)}")
        if value.timestamp.utcoffset() != timedelta(0):
            raise ValueError("context timestamp must be timezone-aware UTC")
        return value

    @_field_validator("options")
    @classmethod
    def _check_options(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) < 2:
            raise ValueError("at least two options are required")
        return value

    if _model_validator is not None:

        @_model_validator(mode="after")
        def _check_winner_after(self) -> "DecisionRecord":
            _validate_record_winner(
                self.options, self.winner_index, self.affirmative_wins
            )
            _validate_record_algorithms(
                self.round_algorithms,
                self.algorithm,
                self.algorithm_version,
                self.display_name,
            )
            return self

    else:  # pragma: no cover - pydantic v1 compatibility
        assert _root_validator is not None

        @_root_validator  # pyright: ignore[reportCallIssue]
        def _check_winner_fields(  # pyright: ignore[reportUnusedFunction]
            cls, values: dict[str, object]
        ) -> dict[str, object]:
            options = values.get("options")
            winner_index = values.get("winner_index")
            affirmative_wins = values.get("affirmative_wins")
            if (
                isinstance(options, tuple)
                and isinstance(winner_index, (int, type(None)))
                and isinstance(affirmative_wins, bool)
            ):
                _validate_record_winner(options, winner_index, affirmative_wins)
            round_algorithms = values.get("round_algorithms")
            algorithm = values.get("algorithm")
            algorithm_version = values.get("algorithm_version")
            display_name = values.get("display_name")
            if (
                isinstance(round_algorithms, tuple)
                and isinstance(algorithm, str)
                and isinstance(algorithm_version, int)
                and isinstance(display_name, str)
            ):
                _validate_record_algorithms(
                    round_algorithms,
                    algorithm,
                    algorithm_version,
                    display_name,
                )
            return values

    @property
    def winning_index(self) -> int:
        """Return the winning option index, tolerating legacy records."""
        if self.winner_index is not None:
            return self.winner_index
        return 0 if self.affirmative_wins else 1

    @property
    def used_algorithms(self) -> tuple[AlgorithmUse, ...]:
        """Return distinct algorithms in first-use order."""
        if self.round_algorithms is None:
            return (
                AlgorithmUse(
                    name=self.algorithm,
                    version=self.algorithm_version,
                    display_name=self.display_name,
                ),
            )
        return _unique_algorithm_uses(self.round_algorithms)


Calculator: TypeAlias = Callable[[DecisionContext], bool]
"""Return ``True`` for the affirmative/first option, ``False`` otherwise."""


@dataclass(frozen=True, slots=True)
class Explanation:
    """One algorithm result with human-readable calculation steps."""

    answer: bool
    steps: tuple[str, ...]


Explain: TypeAlias = Callable[[DecisionContext], Explanation]
"""Return the answer plus the intermediate values that produced it."""


@dataclass(frozen=True, slots=True)
class Algorithm:
    """Runtime metadata for one selectable decision algorithm.

    This object is never serialized: ``calculate`` is a callable. The registry
    and persistence layers may store ``name``/``version`` instead.
    """

    name: str
    version: int
    weight: int
    calculate: Calculator
    display_name: str | None = None
    explain: Explain | None = None

    def __post_init__(self) -> None:
        if not self.name or self.name == "random":
            raise ValueError(f"invalid algorithm name: {self.name!r}")
        if self.version < 1:
            raise ValueError(f"{self.name}: version must be >= 1")
        if self.weight < 0:
            raise ValueError(f"{self.name}: weight must be >= 0")
        if not callable(self.calculate):
            raise TypeError(f"{self.name}: calculate must be callable")
        if self.display_name is not None and not self.display_name:
            raise ValueError(f"{self.name}: display_name must be non-empty")
        if self.explain is not None and not callable(self.explain):
            raise TypeError(f"{self.name}: explain must be callable")

    @property
    def label(self) -> str:
        """Return the user-facing name, falling back to the stable name."""
        return self.display_name or self.name


Selector: TypeAlias = Callable[[DecisionContext], Algorithm]
"""Pick one algorithm from a context; it cannot see the command text."""


@dataclass(frozen=True, slots=True)
class Decision:
    """The answer together with the algorithms and operator count behind it.

    ``options`` keeps every candidate in original display order and
    ``winner_index`` records which one the decider selected, so identical
    candidates stay distinguishable. ``answer`` is the winning text itself.
    ``round_algorithms`` records the algorithm used by each decider call;
    scalar ``algorithm``/``algorithm_version``/``display_name`` describe the
    first round for backward compatibility.
    """

    options: tuple[str, ...]
    winner_index: int
    algorithm: str
    algorithm_version: int
    display_name: str
    operator_count: int
    steps: tuple[str, ...] = ()
    round_algorithms: tuple[AlgorithmUse, ...] = ()

    def __post_init__(self) -> None:
        if len(self.options) < 2:
            raise ValueError("at least two options are required")
        if not 0 <= self.winner_index < len(self.options):
            raise ValueError("winner_index must be within the options range")
        if self.round_algorithms:
            first = self.round_algorithms[0]
            if (
                first.name != self.algorithm
                or first.version != self.algorithm_version
                or first.display_name != self.display_name
            ):
                raise ValueError("primary algorithm fields must match the first round")

    @property
    def answer(self) -> str:
        """Return the winning option text."""
        return self.options[self.winner_index]

    @property
    def used_algorithms(self) -> tuple[AlgorithmUse, ...]:
        """Return distinct algorithms in first-use order."""
        if not self.round_algorithms:
            return (
                AlgorithmUse(
                    name=self.algorithm,
                    version=self.algorithm_version,
                    display_name=self.display_name,
                ),
            )
        return _unique_algorithm_uses(self.round_algorithms)

    @property
    def decider_label(self) -> str:
        """Return the display header label; count distinct algorithms if >1."""
        used = self.used_algorithms
        if len(used) == 1:
            return used[0].display_name
        return f"{len(used)} 种算法"


@dataclass(slots=True)
class OperatorTally:
    """Mutable count of 64-bit operators derived within one decision."""

    count: int = 0

    def increment(self) -> None:
        self.count += 1


_operator_tally: ContextVar[OperatorTally | None] = ContextVar(
    "lavi_operator_tally", default=None
)


@contextmanager
def count_operators() -> Iterator[OperatorTally]:
    """Count the operators derived inside the block without changing values."""
    tally = OperatorTally()
    token = _operator_tally.set(tally)
    try:
        yield tally
    finally:
        _operator_tally.reset(token)


def capture_context() -> DecisionContext:
    """Sample UTC time, process id and three fresh 64-bit nonces exactly once."""
    return DecisionContext(
        timestamp=datetime.now(timezone.utc),
        pid=os.getpid(),
        nonce1=secrets.randbits(64),
        nonce2=secrets.randbits(64),
        nonce3=secrets.randbits(64),
    )


def derive_seed(context: DecisionContext, *, purpose: str) -> int:
    """Hash one decision context into a stable 64-bit seed for ``purpose``.

    The purpose string keeps selector and algorithm randomness independent.
    Callers must not sample entropy themselves; the context is the only input.
    """
    material = "|".join(
        (
            purpose,
            context.timestamp.isoformat(),
            str(context.pid),
            str(context.nonce1),
            str(context.nonce2),
            str(context.nonce3),
        )
    )
    digest = hashlib.blake2b(material.encode(), digest_size=8, person=b"lavi")
    tally = _operator_tally.get()
    if tally is not None:
        tally.increment()
    return int.from_bytes(digest.digest(), "big")


def _algorithm_purpose(name: str, version: int) -> str:
    return f"algorithm:{name}:v{version}"


def derive_algorithm_seed(context: DecisionContext, *, name: str, version: int) -> int:
    """Derive the seed for one algorithm, separated by its stable identity."""
    return derive_seed(context, purpose=_algorithm_purpose(name, version))


def derive_algorithm_operators(
    context: DecisionContext,
    *,
    name: str,
    version: int,
    stage: str,
    count: int,
) -> tuple[int, ...]:
    """Derive independent full-width operators for one algorithm stage."""
    if not stage:
        raise ValueError("stage must be non-empty")
    if count < 0:
        raise ValueError("count must be non-negative")
    return tuple(
        derive_seed(
            context,
            purpose=f"{_algorithm_purpose(name, version)}:{stage}:operator:{index}",
        )
        for index in range(1, count + 1)
    )


def derive_bits(
    context: DecisionContext, *, purpose: str, count: int
) -> tuple[int, ...]:
    """Derive ``count`` independent bits for ``purpose``.

    Each bit is the most significant bit of its own BLAKE2b operator, so the
    sampled context data participates directly in the computation instead of
    seeding a separate PRNG. Separate operators keep the marks independent.
    """
    if count < 0:
        raise ValueError("count must be non-negative")
    return tuple(
        (derive_seed(context, purpose=f"{purpose}:operator:{index}") >> 63) & 1
        for index in range(1, count + 1)
    )


def derive_algorithm_bits(
    context: DecisionContext,
    *,
    name: str,
    version: int,
    stage: str,
    count: int,
) -> tuple[int, ...]:
    """Derive independent bits for one stage of a named algorithm version."""
    if not stage:
        raise ValueError("stage must be non-empty")
    return derive_bits(
        context,
        purpose=f"{_algorithm_purpose(name, version)}:{stage}",
        count=count,
    )
