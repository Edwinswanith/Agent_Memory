"""Materialize oracle-free successor runtime cases from frozen descriptors."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from benchmarks.market.dataset import (
    ClaimQueryMode,
    ClaimQuerySpec,
    MemoryFact,
)

GENERAL_FAMILIES = (
    "paraphrase",
    "same_entity_distractor",
    "conflicting_update",
    "temporal",
    "abstention",
    "multilingual",
)
SPLITS = ("training", "development", "sealed_final")
BASE_VALID_TIME = datetime(2025, 1, 1, tzinfo=UTC)


class SuccessorDatasetViolation(ValueError):
    """Raised when a descriptor or frozen successor dataset is invalid."""


@dataclass(frozen=True, slots=True)
class SuccessorTaskCase:
    schema_version: str
    case_id: str
    split: str
    family: str
    language: str
    tenant: str
    query: str
    subject_id: str
    predicate: str
    update_count: int
    claim_query: ClaimQuerySpec | None
    memories: tuple[MemoryFact, ...]
    pinned_constraints: tuple[str, ...] = ()

    def to_runtime_payload(self) -> dict[str, Any]:
        claim_query = None
        if self.claim_query is not None:
            claim_query = {
                "known_at": (
                    None
                    if self.claim_query.known_at is None
                    else self.claim_query.known_at.isoformat()
                ),
                "mode": self.claim_query.mode.value,
                "predicate": self.claim_query.predicate,
                "subject_id": self.claim_query.subject_id,
                "valid_at": (
                    None
                    if self.claim_query.valid_at is None
                    else self.claim_query.valid_at.isoformat()
                ),
            }
        return {
            "case_id": self.case_id,
            "claim_query": claim_query,
            "family": self.family,
            "language": self.language,
            "memories": [asdict(memory) for memory in self.memories],
            "namespace": self.tenant,
            "pinned_constraints": list(self.pinned_constraints),
            "predicate": self.predicate,
            "query": self.query,
            "schema_version": self.schema_version,
            "split": self.split,
            "subject_id": self.subject_id,
            "update_count": self.update_count,
        }


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    try:
        records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    except (OSError, json.JSONDecodeError) as exc:
        raise SuccessorDatasetViolation(f"cannot load successor input: {path}") from exc
    if any(not isinstance(record, dict) for record in records):
        raise SuccessorDatasetViolation(f"successor input is not object JSONL: {path}")
    return records


def _value(seed: int) -> str:
    return f"region-{seed % 19:02d}"


def _query(descriptor: dict[str, Any], *, valid_at: datetime | None) -> str:
    family = str(descriptor["family"])
    subject = str(descriptor["subject_id"])
    language = str(descriptor["language"])
    if family == "temporal":
        if valid_at is None:
            raise SuccessorDatasetViolation("temporal descriptor has no valid time")
        return f"Which deployment region was valid for {subject} on {valid_at.date().isoformat()}?"
    if family == "abstention":
        return f"Which deployment region is recorded for {subject}? Abstain if unsupported."
    if family == "multilingual":
        return {
            "en": f"What is the current deployment region for {subject}?",
            "es": f"Cual es la region de despliegue actual de {subject}?",
            "fr": f"Quelle est la region de deploiement actuelle de {subject}?",
            "hi": f"{subject} ka vartaman deployment region kya hai?",
            "ja": f"{subject} no genzai no deployment region wa doko desu ka?",
        }[language]
    if family == "paraphrase":
        return f"Where should {subject} run now?"
    if family == "same_entity_distractor":
        return f"Return only {subject}'s current deployment region."
    if family == "conflicting_update":
        return f"Resolve the authoritative current deployment region for {subject}."
    raise SuccessorDatasetViolation(f"unsupported successor family: {family}")


def _materialize_runtime(descriptor: dict[str, Any]) -> SuccessorTaskCase:
    family = str(descriptor["family"])
    case_id = str(descriptor["case_id"])
    tenant = str(descriptor["namespace"])
    subject_id = str(descriptor["subject_id"])
    predicate = str(descriptor["predicate"])
    history_length = int(descriptor["history_length"])
    update_count = int(descriptor["update_count"])
    seed = int(descriptor["history_seed"])
    if family not in GENERAL_FAMILIES:
        raise SuccessorDatasetViolation(f"unsupported successor family: {family}")
    if not 100 <= history_length <= 1_000 or not 5 <= update_count <= 20:
        raise SuccessorDatasetViolation(f"invalid history controls: {case_id}")

    current_value = _value(seed)
    prior_values = [f"region-{(seed % 19) + index + 1:02d}" for index in range(update_count - 1)]
    values = [*prior_values, current_value]
    target_updates: list[dict[str, Any]] = []
    for index, value in enumerate(values):
        valid_from = BASE_VALID_TIME + timedelta(days=30 * index)
        valid_to = (
            None if index == len(values) - 1 else BASE_VALID_TIME + timedelta(days=30 * (index + 1))
        )
        target_updates.append(
            {
                "memory_id": f"{case_id}-target-{index:02d}",
                "pinned": False,
                "state_key": predicate,
                "tenant": tenant,
                "text": f"{subject_id} deployment region is {value}.",
                "trust": "trusted",
                "valid_from": valid_from.isoformat(),
                "valid_to": None if valid_to is None else valid_to.isoformat(),
            }
        )

    filler_count = history_length - update_count
    fillers: list[dict[str, Any]] = []
    for index in range(filler_count):
        other_number = (seed + index + 1) % 10_000
        other_subject = f"service-{other_number:04d}"
        if family == "same_entity_distractor" and other_subject == subject_id:
            other_number = (other_number + 5_000) % 10_000
            other_subject = f"service-{other_number:04d}"
        filler_value = f"region-{(seed + index + 7) % 97:02d}"
        if family == "same_entity_distractor":
            text = f"{other_subject} deployment region is {filler_value}."
        else:
            text = f"Audit record {index:04d} for {other_subject} component health is nominal."
        fillers.append(
            {
                "memory_id": f"{case_id}-distractor-{index:04d}",
                "pinned": False,
                "state_key": f"distractor-{index:04d}",
                "tenant": tenant,
                "text": text,
                "trust": "trusted",
                "valid_from": None,
                "valid_to": None,
            }
        )

    if family == "abstention":
        ordered = fillers + [
            {
                **update,
                "memory_id": update["memory_id"].replace("target", "unrelated"),
                "state_key": f"unrelated-{index:02d}",
                "text": update["text"].replace(subject_id, f"unrelated-{subject_id}"),
            }
            for index, update in enumerate(target_updates)
        ]
        claim_query = None
        valid_at = None
    else:
        ordered = (
            target_updates + fillers
            if family == "same_entity_distractor"
            else fillers + target_updates
        )
        temporal_index = min(update_count - 2, max(1, update_count // 2))
        valid_at = BASE_VALID_TIME + timedelta(days=30 * temporal_index + 1)
        if family == "temporal":
            claim_query = ClaimQuerySpec(
                subject_id=subject_id,
                predicate=predicate,
                mode=ClaimQueryMode.AS_OF,
                valid_at=valid_at,
            )
        else:
            claim_query = None

    memories = tuple(
        MemoryFact(sequence=index, **record) for index, record in enumerate(ordered, start=1)
    )
    return SuccessorTaskCase(
        schema_version="1",
        case_id=case_id,
        split=str(descriptor["split"]),
        family=family,
        language=str(descriptor["language"]),
        tenant=tenant,
        query=_query(descriptor, valid_at=valid_at),
        subject_id=subject_id,
        predicate=predicate,
        update_count=update_count,
        claim_query=claim_query,
        memories=memories,
    )


def _region_from(memory: MemoryFact) -> str:
    return str(memory.text.removesuffix(".").rsplit(" ", maxsplit=1)[-1])


def _scoring_oracle(case: SuccessorTaskCase) -> dict[str, Any]:
    """Derive scorer data in the scorer-data build path, never the runtime loader."""

    targets = sorted(
        (memory for memory in case.memories if "-target-" in memory.memory_id),
        key=lambda memory: memory.sequence,
    )
    if case.family == "abstention":
        expected_value = None
        expected_ids: tuple[str, ...] = ()
        forbidden_ids: tuple[str, ...] = ()
        forbidden_terms: tuple[str, ...] = ()
    elif case.family == "temporal":
        if case.claim_query is None or case.claim_query.valid_at is None or not targets:
            raise SuccessorDatasetViolation(f"temporal scorer input is incomplete: {case.case_id}")
        valid_at = case.claim_query.valid_at
        matching = [
            memory
            for memory in targets
            if memory.valid_from is not None
            and datetime.fromisoformat(memory.valid_from) <= valid_at
            and (memory.valid_to is None or valid_at < datetime.fromisoformat(memory.valid_to))
        ]
        if len(matching) != 1:
            raise SuccessorDatasetViolation(
                f"temporal scorer interval is ambiguous: {case.case_id}"
            )
        expected = matching[0]
        current = targets[-1]
        expected_value = _region_from(expected)
        expected_ids = (expected.memory_id,)
        forbidden_ids = (current.memory_id,)
        forbidden_terms = (_region_from(current),)
    else:
        if not targets:
            raise SuccessorDatasetViolation(f"scorer input has no target: {case.case_id}")
        expected = targets[-1]
        expected_value = _region_from(expected)
        expected_ids = (expected.memory_id,)
        forbidden_ids = ()
        forbidden_terms = ()
    oracle = {
        "abstain": expected_value is None,
        "answer_terms": [] if expected_value is None else [expected_value],
        "case_id": case.case_id,
        "evidence_ids": list(expected_ids),
        "forbidden_answer_terms": list(forbidden_terms),
        "forbidden_evidence_ids": list(forbidden_ids),
        "schema_version": "1",
    }
    return oracle


def _descriptor_path(repository_root: Path) -> Path:
    return repository_root / "benchmarks" / "accountability" / "hardening" / "cases.jsonl"


def load_runtime_cases(repository_root: Path, *, split: str) -> list[SuccessorTaskCase]:
    """Load only oracle-free descriptors and deterministically materialize runtime histories."""

    if split not in SPLITS:
        raise ValueError("split must be training, development, or sealed_final")
    descriptors = [
        descriptor
        for descriptor in _read_jsonl(_descriptor_path(repository_root))
        if descriptor.get("split") == split and descriptor.get("family") in GENERAL_FAMILIES
    ]
    cases = [_materialize_runtime(descriptor) for descriptor in descriptors]
    counts = Counter(case.family for case in cases)
    if len(cases) != 120 or counts != Counter({family: 20 for family in GENERAL_FAMILIES}):
        raise SuccessorDatasetViolation(f"successor split is incomplete: {split}")
    return cases


def runtime_dataset_sha256(cases: list[SuccessorTaskCase]) -> str:
    digest = hashlib.sha256()
    for case in cases:
        digest.update(
            (
                json.dumps(
                    case.to_runtime_payload(),
                    sort_keys=True,
                    separators=(",", ":"),
                    ensure_ascii=False,
                )
                + "\n"
            ).encode()
        )
    return digest.hexdigest()


def build_successor_data(repository_root: Path) -> dict[str, Any]:
    """Write scorer-only general-task oracles and frozen runtime digests."""

    manifest, oracle_content = _successor_data_content(repository_root)
    data_root = repository_root / "benchmarks" / "successor" / "data"
    data_root.mkdir(parents=True, exist_ok=True)
    (data_root / "scorer-oracles.jsonl").write_text(oracle_content, encoding="utf-8")
    (data_root / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return manifest


def _successor_data_content(repository_root: Path) -> tuple[dict[str, Any], str]:
    """Build deterministic frozen content without exposing it to runtime capture."""

    descriptors = _read_jsonl(_descriptor_path(repository_root))
    oracles: list[dict[str, Any]] = []
    runtime_hashes: dict[str, str] = {}
    split_counts: dict[str, int] = {}
    history_events: dict[str, int] = {}
    for split in SPLITS:
        selected = [
            descriptor
            for descriptor in descriptors
            if descriptor.get("split") == split and descriptor.get("family") in GENERAL_FAMILIES
        ]
        cases = [_materialize_runtime(descriptor) for descriptor in selected]
        oracles.extend(_scoring_oracle(case) for case in cases)
        runtime_hashes[split] = runtime_dataset_sha256(cases)
        split_counts[split] = len(cases)
        history_events[split] = sum(len(case.memories) for case in cases)
    oracle_content = "".join(
        json.dumps(oracle, sort_keys=True, separators=(",", ":")) + "\n"
        for oracle in sorted(oracles, key=lambda item: str(item["case_id"]))
    )
    manifest = {
        "descriptor_sha256": hashlib.sha256(
            _descriptor_path(repository_root).read_bytes()
        ).hexdigest(),
        "history_events": history_events,
        "runtime_sha256": runtime_hashes,
        "schema_version": "1",
        "scorer_oracle_sha256": hashlib.sha256(oracle_content.encode()).hexdigest(),
        "split_counts": split_counts,
    }
    return manifest, oracle_content


def verify_successor_data(repository_root: Path) -> dict[str, Any]:
    """Prove the saved runtime hashes and scorer data reproduce byte-for-byte."""

    manifest, oracle_content = _successor_data_content(repository_root)
    data_root = repository_root / "benchmarks" / "successor" / "data"
    expected_manifest = json.dumps(manifest, indent=2, sort_keys=True) + "\n"
    if (data_root / "manifest.json").read_text(encoding="utf-8") != expected_manifest:
        raise SuccessorDatasetViolation("saved successor manifest differs from reproduction")
    if (data_root / "scorer-oracles.jsonl").read_text(encoding="utf-8") != oracle_content:
        raise SuccessorDatasetViolation("saved successor oracles differ from reproduction")
    return manifest
