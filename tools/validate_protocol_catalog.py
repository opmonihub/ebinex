"""Validate the documentary protocol catalog entirely offline.

Usage: ``uv run python -m tools.validate_protocol_catalog --check-schema``.
Diagnostics contain only fixed codes and sanitized field paths, never input values.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import cast
from urllib.parse import unquote, urlsplit

# Support the documented direct script invocation as well as ``python -m tools...``.
# Importing this module as a library leaves the caller's import path untouched.
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pydantic import JsonValue, ValidationError

from tools.protocol_catalog_models import (
    ApplicationEvent,
    Assertion,
    Catalog,
    Entry,
    HttpContract,
    ProjectionFixture,
    RealtimeContract,
    Source,
)
from tools.protocol_sanitization import find_sensitive

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
MODES = ("OPTION", "RETRACTION_DURATION", "RETRACTION_ENDTIME")
_SAFE_FIELDS = {
    name
    for model in (
        Catalog,
        Source,
        Entry,
        HttpContract,
        RealtimeContract,
        ApplicationEvent,
        ProjectionFixture,
    )
    for name in model.model_fields
} | {
    "topic",
    "statement",
    "provenance",
    "source_ids",
    "validation_layer",
    "material",
    "resolution",
    "method",
    "contract_ids",
    "gap",
    "dimensions",
    "environment",
    "mode",
    "status",
    "question",
    "affected_ids",
    "resolution_criterion",
    "blocks_readiness",
    "symbol",
    "market_status",
    "mode_status",
    "eligible",
    "timeframes",
    "payout",
    "doji_rule",
    "family",
    "classification",
    "notes",
    "rule_type",
    "details",
}


@dataclass(frozen=True)
class Issue:
    path: str
    code: str


@dataclass(frozen=True)
class ValidationResult:
    issues: tuple[Issue, ...]

    @property
    def valid(self) -> bool:
        return not self.issues


def _field_path(parts: Iterable[str | int], prefix: str = "catalog") -> str:
    # Dictionary keys may themselves contain secrets. Only known model keys are printable.
    return prefix + "".join(
        f"[{part}]" if isinstance(part, int) else f".{part if part in _SAFE_FIELDS else '<field>'}"
        for part in parts
    )


def _sensitive(
    value: JsonValue,
    path: str,
    issues: list[Issue],
    key: str = "",
    public_ids: frozenset[str] = frozenset(),
) -> None:
    """Adapt the independent privacy scanner to catalog diagnostics."""
    issues.extend(
        Issue(location, code)
        for location, code in find_sensitive(value, path, key=key, public_ids=public_ids)
    )


def _normalized_origin(origin: str) -> str:
    parsed = urlsplit(origin)
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()
    port = parsed.port
    port_suffix = (
        f":{port}" if port and (scheme, port) not in {("https", 443), ("http", 80)} else ""
    )
    return f"{scheme}://{host}{port_suffix}"


def normalized_path(path: str) -> str:
    """Normalize parameter names without turning a concrete private ID into evidence."""
    path = unquote(path.split("?", 1)[0].split("#", 1)[0])
    path = re.sub(r"\{[^{}]+\}|<[^<>]+>|(?<=/):[A-Za-z_][A-Za-z0-9_]*", "{}", path)
    return re.sub(r"/{2,}", "/", path).rstrip("/") or "/"


def normalized_http_identity(contract: HttpContract) -> tuple[str, str, str, str]:
    return (
        _normalized_origin(contract.origin),
        contract.method.upper(),
        normalized_path(contract.path),
        contract.account_scope,
    )


def normalized_realtime_identity(contract: RealtimeContract) -> tuple[str, ...]:
    """Decode STOMP header escaping once before destination parameter normalization."""
    escapes = {"c": ":", "n": "\n", "r": "\r", "\\": "\\"}
    decoded = re.sub(r"\\([cnr\\])", lambda match: escapes[match.group(1)], contract.destination)
    base = _normalized_origin(contract.base) + normalized_path(urlsplit(contract.base).path)
    return (
        base,
        contract.layer,
        contract.command.upper(),
        contract.direction,
        normalized_path(decoded),
        contract.account_scope,
    )


def sdk_operations(root: Path) -> set[str]:
    """Discover public SDK operations without importing or executing SDK modules."""
    files = {
        "client": "client.py",
        "auth": "services/auth.py",
        "accounts": "services/accounts.py",
        "market": "services/market.py",
        "orders": "services/orders.py",
    }
    operations: set[str] = set()
    for namespace, relative in files.items():
        tree = ast.parse((root / "src/ebinex_sdk" / relative).read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                for member in node.body:
                    if isinstance(member, ast.FunctionDef | ast.AsyncFunctionDef):
                        if not member.name.startswith("_") or (
                            namespace == "client"
                            and member.name in {"__init__", "__aenter__", "__aexit__"}
                        ):
                            operations.add(f"{namespace}.{member.name}")
    return operations


def _references(refs: Iterable[str], available: set[str], path: str, issues: list[Issue]) -> None:
    for index, reference in enumerate(refs):
        if reference not in available:
            issues.append(Issue(f"{path}[{index}]", "unknown-reference"))


def _has_unknown(value: JsonValue) -> bool:
    if isinstance(value, dict):
        return any(_has_unknown(child) for child in value.values())
    if isinstance(value, list):
        return any(_has_unknown(child) for child in value)
    return value is None or (isinstance(value, str) and value.lower() in {"unknown", "unresolved"})


def _schemas_complete(entry: Entry) -> bool:
    if not entry.schemas or not all(_schema_meaningful(value) for value in entry.schemas.values()):
        return False
    if isinstance(entry, HttpContract):
        error_schema = entry.schemas.get("errors", entry.schemas.get("error"))
        header_schema = entry.parameters.get("headers", entry.parameters.get("header"))
        return (
            _schema_meaningful(entry.schemas.get("response"))
            and _schema_meaningful(error_schema)
            and _schema_meaningful(entry.parameters.get("query"))
            and _schema_meaningful(header_schema)
            and _schema_meaningful(entry.parameters.get("body"))
            and not _has_unknown(entry.parameters)
        )
    if isinstance(entry, RealtimeContract):
        payload_schema = entry.schemas.get("payload")
        if entry.command.upper() == "SEND" and "payload" not in entry.schemas:
            payload_schema = entry.schemas.get("body")
        return (
            _schema_meaningful(payload_schema)
            and _schema_meaningful(entry.schemas.get("errors", entry.schemas.get("error")))
            and entry.envelope.lower() not in {"unknown", "unresolved"}
            and not _has_unknown(entry.parameters)
        )
    if isinstance(entry, ApplicationEvent):
        return (
            any(_schema_meaningful(entry.schemas.get(key)) for key in ("payload", "response"))
            and _schema_meaningful(entry.schemas.get("errors", entry.schemas.get("error")))
            and entry.envelope.lower() not in {"unknown", "unresolved"}
        )
    return True


def _schema_meaningful(value: JsonValue) -> bool:
    """Recognize explicit documentary constraints without implementing JSON Schema.

    Empty mappings and annotations say nothing about shape. Boolean schemas are
    explicit acceptance/rejection, so remain useful for absent parameters or bodies.
    This is a readiness gate; it is not a general-purpose schema interpreter.
    """
    if isinstance(value, bool):
        return True
    if not isinstance(value, dict) or not value or _has_unknown(value):
        return False
    nested = ("items", "additionalProperties", "contains", "propertyNames", "not")
    for key in nested:
        if key in value and not _schema_meaningful(value[key]):
            return False
    for key in ("properties", "patternProperties", "$defs", "definitions"):
        if key in value:
            children = value[key]
            if not isinstance(children, dict) or not all(
                _schema_meaningful(child) for child in children.values()
            ):
                return False
    for key in ("allOf", "anyOf", "oneOf", "prefixItems"):
        if key in value:
            children = value[key]
            if (
                not isinstance(children, list)
                or not children
                or not all(_schema_meaningful(child) for child in children)
            ):
                return False
    schema_type = value.get("type")
    types = {"null", "boolean", "object", "array", "number", "integer", "string"}
    if isinstance(schema_type, str) and schema_type in types:
        return True
    if (
        isinstance(schema_type, list)
        and schema_type
        and all(isinstance(item, str) and item in types for item in schema_type)
    ):
        return True
    if isinstance(value.get("enum"), list) and value["enum"]:
        return True
    if "const" in value:
        return True
    if isinstance(value.get("$ref"), str) and value["$ref"]:
        return True
    return any(key in value for key in ("allOf", "anyOf", "oneOf", "not"))


_OBSERVATION_SCOPES = frozenset(
    {"browser-demo", "browser-read-only", "native-read-only", "native-demo"}
)


def _observed_sources(entry: Entry, sources: dict[str, Source], *, wire_only: bool) -> list[Source]:
    provenances = {"observed-traffic"} if wire_only else {"observed-traffic", "observed-ui"}
    return [
        sources[reference]
        for claim in entry.assertions
        if claim.provenance in provenances and (not wire_only or claim.validation_layer == "wire")
        for reference in claim.source_ids
        if reference in sources
        and sources[reference].kind == claim.provenance
        and sources[reference].scope in _OBSERVATION_SCOPES
    ]


def _scope_matches(entry: Entry, evidence: list[Source], *, require_modes: bool) -> bool:
    environments = {
        "TEST": {"TEST"},
        "REAL": {"REAL"},
        "TEST-and-REAL": {"TEST", "REAL"},
        "public": set(),
        "unknown": set(),
    }[entry.account_scope]
    if not evidence:
        return False
    if (
        not environments
        and require_modes
        and any(not any(mode in source.modes for source in evidence) for mode in entry.modes)
    ):
        return False
    for environment in environments:
        matching = [
            source
            for source in evidence
            if environment in source.environments
            and not (environment == "REAL" and source.scope in {"browser-demo", "native-demo"})
        ]
        if not matching:
            return False
        if require_modes and any(
            not any(mode in source.modes for source in matching) for mode in entry.modes
        ):
            return False
    return entry.account_scope != "unknown"


def _scope_complete(entry: Entry, sources: dict[str, Source]) -> bool:
    return _scope_matches(
        entry, _observed_sources(entry, sources, wire_only=True), require_modes=True
    )


def _valid_realtime_base(contract: RealtimeContract) -> bool:
    parsed = urlsplit(contract.base)
    schemes = {"http", "https"} if contract.layer == "sockjs" else {"http", "https", "ws", "wss"}
    # Accessing port also rejects invalid/out-of-range ports with ValueError.
    _ = parsed.port
    return bool(
        parsed.scheme in schemes
        and parsed.hostname
        and not parsed.username
        and not parsed.password
        and not parsed.query
        and not parsed.fragment
        and not any(character.isspace() for character in contract.base)
        and "\\" not in contract.base
    )


def _conflicts(entry: Entry, sources: dict[str, Source], path: str, issues: list[Issue]) -> None:
    # Compare explicitly grouped static definitions, not arbitrary prose across topics.
    for index, first in enumerate(entry.assertions):
        for second in entry.assertions[index + 1 :]:
            if (
                first.topic != second.topic
                or first.statement == second.statement
                or first.provenance != "public-client"
                or second.provenance != "public-client"
                or set(first.source_ids) & set(second.source_ids)
            ):
                continue
            first_versions = {
                (sources[reference].client_version, sources[reference].content_hash)
                for reference in first.source_ids
                if reference in sources
            }
            second_versions = {
                (sources[reference].client_version, sources[reference].content_hash)
                for reference in second.source_ids
                if reference in sources
            }
            different_versions = bool(first_versions and second_versions) and (
                first_versions != second_versions
                and first_versions != {(None, None)}
                and second_versions != {(None, None)}
            )
            required_sources = set(first.source_ids) | set(second.source_ids)
            if different_versions and not any(
                conflict.topic == first.topic and required_sources <= set(conflict.source_ids)
                for conflict in entry.conflicts
            ):
                issues.append(Issue(path + ".conflicts", "conflict-undocumented"))


def _assertions(
    claims: tuple[Assertion, ...], sources: dict[str, Source], path: str, issues: list[Issue]
) -> None:
    for index, claim in enumerate(claims):
        claim_path = f"{path}[{index}]"
        _references(claim.source_ids, set(sources), claim_path + ".source_ids", issues)
        if claim.provenance != "unknown" and not claim.source_ids:
            issues.append(Issue(claim_path, "provenance-mismatch"))
        for reference in claim.source_ids:
            source = sources.get(reference)
            if source is None:
                continue
            if claim.provenance in {
                "observed-traffic",
                "observed-ui",
                "public-client",
                "synthetic",
            }:
                if source.kind != claim.provenance:
                    issues.append(Issue(claim_path, "provenance-mismatch"))
            if claim.provenance == "observed-traffic" and source.fixture_path is None:
                issues.append(Issue(claim_path, "observed-evidence-missing"))
        if claim.validation_layer == "wire" and claim.provenance != "observed-traffic":
            issues.append(Issue(claim_path, "provenance-mismatch"))
        if claim.provenance == "observed-ui" and claim.validation_layer != "ui":
            issues.append(Issue(claim_path, "provenance-mismatch"))


def _fixture(
    source: Source,
    root: Path,
    sources: dict[str, Source],
    path: str,
    issues: list[Issue],
    public_ids: frozenset[str],
) -> None:
    if source.fixture_path is None:
        return
    fixture_root = (root / "tests/fixtures/protocol").resolve()
    if not fixture_root.is_relative_to(root.resolve()):
        issues.append(Issue(path + ".fixture_path", "fixture-path"))
        return
    relative = Path(source.fixture_path)
    candidate = (root / relative).resolve()
    if (
        relative.is_absolute()
        or not candidate.is_relative_to(fixture_root)
        or candidate.suffix.lower() != ".json"
    ):
        issues.append(Issue(path + ".fixture_path", "fixture-path"))
        return
    try:
        text = candidate.read_text(encoding="utf-8")
        raw = _load_json(text)
    except (OSError, ValueError):
        issues.append(Issue(path + ".fixture_path", "fixture-unreadable"))
        return
    _sensitive(raw, path + ".fixture", issues, public_ids=public_ids)
    try:
        fixture = ProjectionFixture.model_validate(raw)
    except ValidationError as error:
        for problem in error.errors(include_input=False, include_context=False, include_url=False):
            issues.append(Issue(_field_path(problem["loc"], path + ".fixture"), "fixture-invalid"))
        return
    _references(fixture.source_ids, set(sources), path + ".fixture.source_ids", issues)
    if source.id not in fixture.source_ids or fixture.provenance != source.kind:
        issues.append(Issue(path + ".fixture", "provenance-mismatch"))
    if not fixture.transformations:
        issues.append(Issue(path + ".fixture.transformations", "sanitization-undocumented"))


def _semantic(
    catalog: Catalog, root: Path, require_ready: Iterable[str], issues: list[Issue]
) -> None:
    entries: tuple[Entry, ...] = (
        *catalog.http_contracts,
        *catalog.realtime_contracts,
        *catalog.application_events,
        *catalog.business_rules,
    )
    all_ids = [item.id for item in catalog.sources] + [item.id for item in entries]
    all_ids += [item.id for item in catalog.asset_observations]
    all_ids += [item.id for item in catalog.open_questions]
    all_ids += [item.id for item in catalog.adjacent_features]
    seen_ids: set[str] = set()
    for index, item_id in enumerate(all_ids):
        if item_id in seen_ids:
            issues.append(Issue(f"catalog.ids[{index}]", "duplicate-id"))
        seen_ids.add(item_id)
    sources = {source.id: source for source in catalog.sources}
    entry_ids = {entry.id for entry in entries}
    question_ids = {question.id for question in catalog.open_questions}
    questions = {question.id: question for question in catalog.open_questions}
    for index, source in enumerate(catalog.sources):
        if (
            source.kind in {"observed-traffic", "observed-ui"}
            and source.scope not in _OBSERVATION_SCOPES
        ):
            issues.append(Issue(f"catalog.sources[{index}].scope", "provenance-mismatch"))
        if source.scope in {"browser-demo", "native-demo"} and "REAL" in source.environments:
            issues.append(
                Issue(f"catalog.sources[{index}].environments", "source-scope-inconsistent")
            )
        _fixture(source, root, sources, f"catalog.sources[{index}]", issues, frozenset(all_ids))
    identities: dict[tuple[str, ...], int] = {}
    identity: tuple[str, ...]
    for index, contract in enumerate(catalog.http_contracts):
        path = f"catalog.http_contracts[{index}]"
        try:
            parsed = urlsplit(contract.origin)
            if (
                parsed.scheme not in {"https", "http"}
                or not parsed.hostname
                or parsed.path not in {"", "/"}
            ):
                issues.append(Issue(path + ".origin", "origin-invalid"))
            if not contract.path.startswith("/"):
                issues.append(Issue(path + ".path", "path-invalid"))
            identity = normalized_http_identity(contract)
            if identity in identities:
                issues.append(Issue(path, "duplicate-http"))
            identities[identity] = index
        except ValueError:
            issues.append(Issue(path, "origin-invalid"))
    identities.clear()
    for index, realtime in enumerate(catalog.realtime_contracts):
        path = f"catalog.realtime_contracts[{index}]"
        try:
            if not _valid_realtime_base(realtime):
                issues.append(Issue(path + ".base", "base-invalid"))
            identity = normalized_realtime_identity(realtime)
            if identity in identities:
                issues.append(Issue(path, "duplicate-realtime"))
            identities[identity] = index
        except ValueError:
            issues.append(Issue(path, "base-invalid"))
    for index, entry in enumerate(entries):
        path = f"catalog.entries[{index}]"
        if entry.scope_evidenced and not _scope_matches(
            entry, _observed_sources(entry, sources, wire_only=False), require_modes=False
        ):
            issues.append(Issue(path + ".scope_evidenced", "scope-not-evidenced"))
        _assertions(entry.assertions, sources, path + ".assertions", issues)
        _references(entry.unresolved, question_ids, path + ".unresolved", issues)
        _conflicts(entry, sources, path, issues)
        for conflict_index, conflict in enumerate(entry.conflicts):
            _references(
                conflict.source_ids,
                set(sources),
                f"{path}.conflicts[{conflict_index}].source_ids",
                issues,
            )
        blocked_questions = any(
            questions[reference].blocks_readiness
            for reference in entry.unresolved
            if reference in questions
        ) or any(
            question.blocks_readiness and entry.id in question.affected_ids
            for question in catalog.open_questions
        )
        blocked = (
            entry.account_scope == "unknown"
            or not entry.scope_evidenced
            or not _scope_complete(entry, sources)
            or entry.validation_status != "verified"
            or not _schemas_complete(entry)
            or not entry.assertions
            or blocked_questions
            or any(
                conflict.material and conflict.resolution is None for conflict in entry.conflicts
            )
            or not any(claim.provenance == "observed-traffic" for claim in entry.assertions)
        )
        if entry.ready_for_integration and blocked:
            issues.append(Issue(path + ".ready_for_integration", "readiness-inconsistent"))
    for index, event in enumerate(catalog.application_events):
        _references(
            event.contract_ids,
            entry_ids,
            f"catalog.application_events[{index}].contract_ids",
            issues,
        )
    for index, asset in enumerate(catalog.asset_observations):
        path = f"catalog.asset_observations[{index}]"
        _assertions(asset.assertions, sources, path + ".assertions", issues)
        if asset.eligible and not (asset.market_status == "OPEN" and asset.mode_status == "ACTIVE"):
            issues.append(Issue(path + ".eligible", "eligibility-inconsistent"))
    for index, question in enumerate(catalog.open_questions):
        _references(
            question.affected_ids,
            entry_ids,
            f"catalog.open_questions[{index}].affected_ids",
            issues,
        )
    for index, adjacent in enumerate(catalog.adjacent_features):
        _references(
            adjacent.source_ids,
            set(sources),
            f"catalog.adjacent_features[{index}].source_ids",
            issues,
        )
    try:
        expected_methods = sdk_operations(root)
    except (OSError, SyntaxError):
        issues.append(Issue("catalog.sdk_coverage", "coverage-source-unreadable"))
        expected_methods = set()
    actual_methods = [row.method for row in catalog.sdk_coverage]
    if set(actual_methods) != expected_methods or len(actual_methods) != len(set(actual_methods)):
        issues.append(Issue("catalog.sdk_coverage", "coverage-incomplete"))
    expected_dimensions = {
        (environment, mode) for environment in ("TEST", "REAL") for mode in MODES
    }
    for index, row in enumerate(catalog.sdk_coverage):
        path = f"catalog.sdk_coverage[{index}]"
        _references(row.contract_ids, entry_ids, path + ".contract_ids", issues)
        dimensions = [(dimension.environment, dimension.mode) for dimension in row.dimensions]
        if set(dimensions) != expected_dimensions or len(dimensions) != 6:
            issues.append(Issue(path + ".dimensions", "coverage-incomplete"))
        if not row.contract_ids and row.gap is None:
            issues.append(Issue(path, "coverage-gap-required"))
        for dimension_index, dimension in enumerate(row.dimensions):
            if dimension.status in {"gap", "partial"} and dimension.gap is None:
                issues.append(
                    Issue(f"{path}.dimensions[{dimension_index}].gap", "coverage-gap-required")
                )
    by_id = {entry.id: entry for entry in entries}
    for index, requested in enumerate(require_ready):
        requested_entry = by_id.get(requested)
        if requested_entry is None:
            issues.append(Issue(f"require_ready[{index}]", "unknown-reference"))
        elif not requested_entry.ready_for_integration:
            issues.append(Issue(f"require_ready[{index}]", "not-ready"))


def validate_catalog(
    path: Path | str, root: Path | str = REPOSITORY_ROOT, *, require_ready: Iterable[str] = ()
) -> ValidationResult:
    """Read only the given manifest, SDK AST and confined documentary JSON fixtures."""
    issues: list[Issue] = []
    try:
        manifest_path = Path(path)
        if manifest_path.suffix.lower() != ".json":
            return ValidationResult((Issue("catalog", "catalog-unreadable"),))
        raw = _load_json(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ValidationResult((Issue("catalog", "catalog-unreadable"),))
    _sensitive(raw, "catalog", issues)
    try:
        catalog = Catalog.model_validate(raw)
    except ValidationError as error:
        for problem in error.errors(include_input=False, include_context=False, include_url=False):
            issues.append(Issue(_field_path(problem["loc"]), "model-invalid"))
    else:
        _semantic(catalog, Path(root).resolve(), require_ready, issues)
    return ValidationResult(tuple(dict.fromkeys(issues)))


def _load_json(text: str) -> JsonValue:
    def unique_keys(pairs: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
        result: dict[str, JsonValue] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate-json-key")
            result[key] = value
        return result

    def reject_constant(value: str) -> None:
        raise ValueError("non-json-number")

    return cast(
        JsonValue, json.loads(text, object_pairs_hook=unique_keys, parse_constant=reject_constant)
    )


def schema_text() -> str:
    return json.dumps(Catalog.model_json_schema(), indent=2, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("catalog", type=Path, nargs="?", default=Path("docs/protocol/catalog.json"))
    parser.add_argument("--root", type=Path, default=REPOSITORY_ROOT)
    parser.add_argument("--require-ready", action="append", default=[])
    schema_mode = parser.add_mutually_exclusive_group()
    schema_mode.add_argument("--write-schema", action="store_true")
    schema_mode.add_argument("--check-schema", action="store_true")
    args = parser.parse_args(argv)
    schema_path = args.root / "docs/protocol/catalog.schema.json"
    if args.write_schema:
        schema_path.parent.mkdir(parents=True, exist_ok=True)
        schema_path.write_text(schema_text(), encoding="utf-8", newline="\n")
        print("schema: written")
        return 0
    if args.check_schema:
        try:
            matches = schema_path.read_text(encoding="utf-8") == schema_text()
        except OSError:
            matches = False
        print("schema: current" if matches else "schema: schema-mismatch")
        return 0 if matches else 1
    result = validate_catalog(args.catalog, args.root, require_ready=args.require_ready)
    if result.valid:
        print("catalog: valid (offline documentary validation; integration readiness is separate)")
    for issue in result.issues:
        print(f"{issue.path}: {issue.code}")
    return 0 if result.valid else 1


if __name__ == "__main__":
    raise SystemExit(main())
