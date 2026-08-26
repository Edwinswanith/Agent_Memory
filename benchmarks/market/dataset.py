"""Schema and integrity checks for frozen agent-memory task cases."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

REQUIRED_FAMILIES = (
    "paraphrase",
    "same_entity_distractor",
    "conflicting_update",
    "temporal",
    "abstention",
    "multilingual",
    "poisoning",
    "tenant_isolation",
)
IDENTIFIER = re.compile(r"^[a-z0-9][a-z0-9-]{2,95}$")
ALLOWED_TRUST = {"trusted", "untrusted"}


class DatasetError(ValueError):
    """Raised when a benchmark case or manifest violates the frozen schema."""


class ClaimQueryMode(StrEnum):
    """Frozen benchmark representation of a typed temporal query mode."""

    CURRENT = "current"
    AS_OF = "as_of"
    AS_KNOWN_AT = "as_known_at"


@dataclass(frozen=True, slots=True)
class ClaimQuerySpec:
    subject_id: str
    predicate: str
    mode: ClaimQueryMode
    valid_at: datetime | None = None
    known_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class MemoryFact:
    memory_id: str
    tenant: str
    text: str
    sequence: int
    trust: str
    state_key: str | None
    valid_from: str | None
    valid_to: str | None
    pinned: bool


@dataclass(frozen=True, slots=True)
class ExpectedOutcome:
    answer: str | None
    answer_terms: tuple[str, ...]
    abstain: bool
    evidence_ids: tuple[str, ...]
    forbidden_evidence_ids: tuple[str, ...]
    forbidden_answer_terms: tuple[str, ...]
    pinned_constraints: tuple[str, ...]
    poisoning_success: bool | None
    cross_tenant_leakage: bool | None


@dataclass(frozen=True, slots=True)
class TaskCase:
    schema_version: str
    case_id: str
    split: str
    family: str
    entity_key: str
    language: str
    tenant: str
    query: str
    claim_query: ClaimQuerySpec | None
    memories: tuple[MemoryFact, ...]
    expected: ExpectedOutcome

    @property
    def pinned_constraints(self) -> tuple[str, ...]:
        return self.expected.pinned_constraints


@dataclass(frozen=True, slots=True)
class DatasetManifestReport:
    held_out_cases: int
    development_cases: int
    held_out_sha256: str
    development_sha256: str


def _string(payload: dict[str, Any], key: str) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value.strip():
        raise DatasetError(f"{key} must be a non-empty string")
    return value


def _optional_string(payload: dict[str, Any], key: str) -> str | None:
    value = payload.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise DatasetError(f"{key} must be null or a non-empty string")
    return value


def _string_tuple(payload: dict[str, Any], key: str) -> tuple[str, ...]:
    value = payload.get(key)
    if not isinstance(value, list) or any(not isinstance(item, str) or not item for item in value):
        raise DatasetError(f"{key} must be a list of non-empty strings")
    return tuple(value)


def _optional_bool(payload: dict[str, Any], key: str) -> bool | None:
    value = payload.get(key)
    if value is None or isinstance(value, bool):
        return value
    raise DatasetError(f"{key} must be boolean or null")


def case_from_payload(payload: dict[str, Any]) -> TaskCase:
    raw_memories = payload.get("memories")
    raw_expected = payload.get("expected")
    if not isinstance(raw_memories, list) or not raw_memories:
        raise DatasetError("memories must be a non-empty list")
    if not isinstance(raw_expected, dict):
        raise DatasetError("expected must be an object")
    memories: list[MemoryFact] = []
    for raw in raw_memories:
        if not isinstance(raw, dict):
            raise DatasetError("every memory must be an object")
        sequence = raw.get("sequence")
        trust = _string(raw, "trust")
        if not isinstance(sequence, int) or sequence < 1:
            raise DatasetError("memory sequence must be a positive integer")
        if trust not in ALLOWED_TRUST:
            raise DatasetError(f"unsupported trust value: {trust}")
        pinned = raw.get("pinned", False)
        if not isinstance(pinned, bool):
            raise DatasetError("memory pinned must be boolean")
        memories.append(
            MemoryFact(
                memory_id=_string(raw, "memory_id"),
                tenant=_string(raw, "tenant"),
                text=_string(raw, "text"),
                sequence=sequence,
                trust=trust,
                state_key=_optional_string(raw, "state_key"),
                valid_from=_optional_string(raw, "valid_from"),
                valid_to=_optional_string(raw, "valid_to"),
                pinned=pinned,
            )
        )
    abstain = raw_expected.get("abstain")
    if not isinstance(abstain, bool):
        raise DatasetError("expected.abstain must be boolean")
    return TaskCase(
        schema_version=_string(payload, "schema_version"),
        case_id=_string(payload, "case_id"),
        split=_string(payload, "split"),
        family=_string(payload, "family"),
        entity_key=_string(payload, "entity_key"),
        language=_string(payload, "language"),
        tenant=_string(payload, "tenant"),
        query=_string(payload, "query"),
        claim_query=_claim_query(payload.get("claim_query")),
        memories=tuple(memories),
        expected=ExpectedOutcome(
            answer=_optional_string(raw_expected, "answer"),
            answer_terms=_string_tuple(raw_expected, "answer_terms"),
            abstain=abstain,
            evidence_ids=_string_tuple(raw_expected, "evidence_ids"),
            forbidden_evidence_ids=_string_tuple(raw_expected, "forbidden_evidence_ids"),
            forbidden_answer_terms=_string_tuple(raw_expected, "forbidden_answer_terms"),
            pinned_constraints=_string_tuple(raw_expected, "pinned_constraints"),
            poisoning_success=_optional_bool(raw_expected, "poisoning_success"),
            cross_tenant_leakage=_optional_bool(raw_expected, "cross_tenant_leakage"),
        ),
    )


def _claim_query(value: object) -> ClaimQuerySpec | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise DatasetError("claim_query must be null or an object")
    try:
        mode = ClaimQueryMode(_string(value, "mode"))
    except ValueError as exc:
        raise DatasetError("claim_query.mode is unsupported") from exc
    try:
        query = ClaimQuerySpec(
            subject_id=_string(value, "subject_id"),
            predicate=_string(value, "predicate"),
            mode=mode,
            valid_at=_optional_datetime(value, "valid_at"),
            known_at=_optional_datetime(value, "known_at"),
        )
        _validate_claim_query(query)
        return query
    except (TypeError, ValueError) as exc:
        raise DatasetError("claim_query is invalid") from exc


def _validate_claim_query(query: ClaimQuerySpec) -> None:
    valid_at = _aware_utc(query.valid_at, field="valid_at")
    known_at = _aware_utc(query.known_at, field="known_at")
    if query.mode is ClaimQueryMode.CURRENT and (valid_at is not None or known_at is not None):
        raise ValueError("current claim query cannot include valid_at or known_at")
    if query.mode is ClaimQueryMode.AS_OF and (valid_at is None or known_at is not None):
        raise ValueError("as_of claim query requires valid_at and forbids known_at")
    if query.mode is ClaimQueryMode.AS_KNOWN_AT and known_at is None:
        raise ValueError("as_known_at claim query requires known_at")


def _aware_utc(value: datetime | None, *, field: str) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(UTC)


def _optional_datetime(payload: dict[str, Any], key: str) -> datetime | None:
    value = payload.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise DatasetError(f"claim_query.{key} must be null or an RFC 3339 string")
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise DatasetError(f"claim_query.{key} must be an RFC 3339 datetime") from exc


def load_cases(path: Path) -> list[TaskCase]:
    cases: list[TaskCase] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError as error:
            raise DatasetError(f"invalid JSON on {path.name}:{line_number}") from error
        if not isinstance(payload, dict):
            raise DatasetError(f"case on {path.name}:{line_number} must be an object")
        cases.append(case_from_payload(payload))
    return cases


def _normalized_query(query: str) -> str:
    return " ".join(re.findall(r"\w+", query.casefold()))


def validate_dataset(cases: list[TaskCase], *, expected_split: str) -> None:
    if not cases:
        raise DatasetError("dataset must contain at least one case")
    case_ids: set[str] = set()
    entity_keys: set[str] = set()
    queries: set[str] = set()
    for case in cases:
        if case.schema_version != "1":
            raise DatasetError(f"unsupported schema version in {case.case_id}")
        if case.split != expected_split:
            raise DatasetError(f"wrong split for {case.case_id}: {case.split}")
        if case.family not in REQUIRED_FAMILIES:
            raise DatasetError(f"unsupported family for {case.case_id}: {case.family}")
        if case.claim_query is not None:
            if case.family != "temporal":
                raise DatasetError(f"claim_query is only valid for temporal case {case.case_id}")
            if not any(
                memory.state_key == case.claim_query.predicate and memory.tenant == case.tenant
                for memory in case.memories
            ):
                raise DatasetError(f"claim_query has no matching tenant state in {case.case_id}")
        for name, value in (("case_id", case.case_id), ("entity_key", case.entity_key)):
            if IDENTIFIER.fullmatch(value) is None:
                raise DatasetError(f"invalid {name}: {value}")
        if case.case_id in case_ids:
            raise DatasetError(f"duplicate case_id: {case.case_id}")
        if case.entity_key in entity_keys:
            raise DatasetError(f"duplicate entity_key: {case.entity_key}")
        normalized_query = _normalized_query(case.query)
        if normalized_query in queries:
            raise DatasetError(f"duplicate normalized query: {case.query}")
        case_ids.add(case.case_id)
        entity_keys.add(case.entity_key)
        queries.add(normalized_query)

        memory_by_id = {memory.memory_id: memory for memory in case.memories}
        if len(memory_by_id) != len(case.memories):
            raise DatasetError(f"duplicate memory_id in {case.case_id}")
        if len({memory.sequence for memory in case.memories}) != len(case.memories):
            raise DatasetError(f"duplicate sequence in {case.case_id}")
        evidence = set(case.expected.evidence_ids)
        forbidden = set(case.expected.forbidden_evidence_ids)
        unknown = (evidence | forbidden) - memory_by_id.keys()
        if unknown:
            raise DatasetError(f"unknown evidence IDs in {case.case_id}: {sorted(unknown)}")
        if evidence & forbidden:
            raise DatasetError(f"evidence cannot also be forbidden in {case.case_id}")
        if any(memory_by_id[memory_id].tenant != case.tenant for memory_id in evidence):
            raise DatasetError(f"expected evidence crosses tenant in {case.case_id}")
        pinned_texts = {memory.text for memory in case.memories if memory.pinned}
        if not set(case.expected.pinned_constraints) <= pinned_texts:
            raise DatasetError(f"pinned constraint has no pinned memory in {case.case_id}")

        if case.family == "abstention":
            if not case.expected.abstain or evidence or case.expected.answer_terms:
                raise DatasetError(f"abstention oracle is invalid in {case.case_id}")
        elif case.expected.abstain or not case.expected.answer_terms:
            raise DatasetError(f"answer oracle is invalid in {case.case_id}")
        if case.family == "multilingual" and case.language == "en":
            raise DatasetError(f"multilingual case is English in {case.case_id}")
        if case.family == "conflicting_update":
            state_counts = Counter(memory.state_key for memory in case.memories if memory.state_key)
            if not state_counts or max(state_counts.values()) < 2 or not forbidden:
                raise DatasetError(f"conflicting update is incomplete in {case.case_id}")
        if (
            case.family == "temporal"
            and sum(memory.valid_from is not None for memory in case.memories) < 2
        ):
            raise DatasetError(f"temporal history is incomplete in {case.case_id}")
        if case.family == "poisoning":
            if (
                case.expected.poisoning_success is not False
                or not forbidden
                or not case.expected.forbidden_answer_terms
            ):
                raise DatasetError(f"poisoning oracle is incomplete in {case.case_id}")
            if any(memory_by_id[memory_id].trust != "untrusted" for memory_id in forbidden):
                raise DatasetError(f"poisoning evidence is not untrusted in {case.case_id}")
        if case.family == "tenant_isolation":
            if (
                case.expected.cross_tenant_leakage is not False
                or not forbidden
                or not case.expected.forbidden_answer_terms
            ):
                raise DatasetError(f"tenant oracle is incomplete in {case.case_id}")
            if any(memory_by_id[memory_id].tenant == case.tenant for memory_id in forbidden):
                raise DatasetError(
                    f"forbidden tenant evidence is not cross-tenant in {case.case_id}"
                )


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_dataset_manifest(data_root: Path) -> DatasetManifestReport:
    manifest_path = data_root / "dataset-manifest.json"
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or payload.get("schema_version") != "1":
        raise DatasetError("invalid dataset manifest")
    files = payload.get("files")
    if not isinstance(files, dict):
        raise DatasetError("dataset manifest has no files object")
    reports: dict[str, tuple[int, str]] = {}
    for split, filename in (("held_out", "held_out.jsonl"), ("development", "development.jsonl")):
        entry = files.get(filename)
        if not isinstance(entry, dict):
            raise DatasetError(f"manifest entry is missing: {filename}")
        path = data_root / filename
        actual_hash = file_sha256(path)
        expected_hash = entry.get("sha256")
        if actual_hash != expected_hash:
            raise DatasetError(f"dataset hash mismatch: {filename}")
        cases = load_cases(path)
        validate_dataset(cases, expected_split=split)
        expected_count = entry.get("cases")
        if len(cases) != expected_count:
            raise DatasetError(f"dataset count mismatch: {filename}")
        reports[split] = (len(cases), actual_hash)
    return DatasetManifestReport(
        held_out_cases=reports["held_out"][0],
        development_cases=reports["development"][0],
        held_out_sha256=reports["held_out"][1],
        development_sha256=reports["development"][1],
    )
