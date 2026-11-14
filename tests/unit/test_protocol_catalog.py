"""Offline behavior of the documentary catalog, including hostile input handling."""

import importlib
import json
import shutil
import subprocess
import sys
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
OPERATIONS = (
    "client.__init__ client.is_connected client.readiness client.connect client.disconnect "
    "client.__aenter__ client.__aexit__ auth.login auth.restore auth.authenticate "
    "auth.invalidate_local auth.logout accounts.list "
    "accounts.select accounts.balance accounts.profile market.list_assets market.get_asset "
    "market.get_timeframes market.operation_surface market.get_candles "
    "market.stream_candles market.stream_ticker "
    "market.stream_order_book orders.place orders.get orders.wait_result orders.history "
    "orders.reconcile orders.diagnostics"
).split()
MODES = ("OPTION", "RETRACTION_DURATION", "RETRACTION_ENDTIME")


def manifest() -> dict[str, Any]:
    """Hand-written incomplete contract; removing a check must invalidate a test below."""
    return {
        "schema_version": "1.0",
        "sources": [
            {
                "id": "source-client",
                "locator": "https://example.invalid/client.js",
                "collected_at": "2026-11-13T12:00:00-03:00",
                "collection_method": "static inspection",
                "client_version": "client-v1",
                "content_hash": None,
                "kind": "public-client",
                "scope": "source-only",
                "fixture_path": None,
            }
        ],
        "http_contracts": [
            {
                "id": "http-assets",
                "purpose": "List assets",
                "account_scope": "TEST",
                "modes": ["OPTION"],
                "assertions": [
                    {
                        "topic": "route",
                        "statement": "Public client refers to this route",
                        "provenance": "public-client",
                        "source_ids": ["source-client"],
                        "validation_layer": "client",
                    }
                ],
                "schemas": {"response": {"type": "array"}},
                "side_effects": "read-only",
                "correlation": [],
                "unresolved": ["q-capture"],
                "conflicts": [],
                "validation_status": "partial",
                "python_validation": "unverified",
                "scope_evidenced": False,
                "ready_for_integration": False,
                "origin": "https://api.example.invalid",
                "method": "GET",
                "path": "/orders/availableSymbols",
                "auth": "Bearer field reference only",
                "parameters": {},
            }
        ],
        "realtime_contracts": [],
        "application_events": [],
        "business_rules": [],
        "asset_observations": [],
        "adjacent_features": [],
        "sdk_coverage": [
            {
                "method": method,
                "contract_ids": ["http-assets"],
                "gap": "Native SDK unverified",
                "dimensions": [
                    {
                        "environment": environment,
                        "mode": mode,
                        "status": "gap",
                        "gap": "No independent integration",
                    }
                    for environment in ("TEST", "REAL")
                    for mode in MODES
                ],
            }
            for method in OPERATIONS
        ],
        "open_questions": [
            {
                "id": "q-capture",
                "question": "Capture wire behavior?",
                "affected_ids": ["http-assets"],
                "resolution_criterion": "Sanitized authorized read capture",
                "blocks_readiness": True,
            }
        ],
    }


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    shutil.copytree(ROOT / "src", tmp_path / "src")
    (tmp_path / "tests/fixtures/protocol").mkdir(parents=True)
    return tmp_path


def validate(data: dict[str, Any], root: Path, **kwargs: Any) -> Any:
    module = importlib.import_module("tools.validate_protocol_catalog")
    path = root / "catalog.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return module.validate_catalog(path, root, **kwargs)


def test_honest_incomplete_catalog_passes_but_required_readiness_fails(workspace: Path) -> None:
    assert validate(manifest(), workspace).valid
    result = validate(manifest(), workspace, require_ready=("http-assets",))
    assert not result.valid
    assert "not-ready" in {issue.code for issue in result.issues}


@pytest.mark.parametrize("change", ["extra", "naive-date", "state", "scope"])
def test_invalid_model_fields_are_rejected(workspace: Path, change: str) -> None:
    data = manifest()
    if change == "extra":
        data["unrecognized"] = True
    elif change == "naive-date":
        data["sources"][0]["collected_at"] = "2026-11-13T12:00:00"
    elif change == "state":
        data["http_contracts"][0]["validation_status"] = "operational"
    else:
        data["http_contracts"][0]["account_scope"] = "DEMO"
    assert not validate(data, workspace).valid


def test_models_are_frozen_and_schema_is_regenerated_from_models() -> None:
    module = importlib.import_module("tools.validate_protocol_catalog")
    catalog = module.Catalog.model_validate(manifest())
    with pytest.raises(ValueError):
        catalog.schema_version = "2.0"
    assert json.loads((ROOT / "docs/protocol/catalog.schema.json").read_text(encoding="utf-8")) == (
        module.Catalog.model_json_schema()
    )


def test_duplicate_ids_across_collections_are_rejected(workspace: Path) -> None:
    data = manifest()
    data["open_questions"][0]["id"] = "http-assets"
    assert "duplicate-id" in {issue.code for issue in validate(data, workspace).issues}


@pytest.mark.parametrize("field", ["source_ids", "unresolved", "contract_ids", "affected_ids"])
def test_broken_references_are_rejected(workspace: Path, field: str) -> None:
    data = manifest()
    if field == "source_ids":
        data["http_contracts"][0]["assertions"][0][field] = ["missing"]
    elif field == "unresolved":
        data["http_contracts"][0][field] = ["missing"]
    elif field == "contract_ids":
        data["sdk_coverage"][0][field] = ["missing"]
    else:
        data["open_questions"][0][field] = ["missing"]
    assert "unknown-reference" in {issue.code for issue in validate(data, workspace).issues}


def test_http_parameter_names_query_and_trailing_slash_do_not_hide_duplicate(
    workspace: Path,
) -> None:
    data = manifest()
    first = data["http_contracts"][0]
    first["path"] = "/orders/{orderId}/"
    second = deepcopy(first)
    second.update(id="http-other", path="/orders/:id?include=public")
    data["http_contracts"].append(second)
    assert "duplicate-http" in {issue.code for issue in validate(data, workspace).issues}
    second["account_scope"] = "REAL"
    assert validate(data, workspace).valid


def realtime(data: dict[str, Any]) -> dict[str, Any]:
    item = deepcopy(data["http_contracts"][0])
    for field in ("origin", "method", "path", "auth"):
        del item[field]
    item.update(
        id="stomp-graph",
        base="https://ws.example.invalid/ws",
        layer="stomp",
        command="SUBSCRIBE",
        direction="client-to-server",
        destination=r"/topic/graph\c{symbol}\c{timeframe}",
        envelope="none",
    )
    return item


def test_stomp_escape_normalization_keeps_command_direction_base_and_scope(workspace: Path) -> None:
    data = manifest()
    item = realtime(data)
    other = deepcopy(item)
    other.update(id="stomp-other", destination="/topic/graph:{asset}:{period}")
    data["realtime_contracts"] = [item, other]
    assert "duplicate-realtime" in {issue.code for issue in validate(data, workspace).issues}
    for field, value in (
        ("command", "SEND"),
        ("direction", "server-to-client"),
        ("base", "https://other.example.invalid/ws"),
        ("account_scope", "REAL"),
    ):
        variant = deepcopy(other)
        variant[field] = value
        data["realtime_contracts"] = [item, variant]
        assert validate(data, workspace).valid


@pytest.mark.parametrize("kind", ["public-client", "synthetic", "observed-ui"])
def test_only_traffic_evidence_can_prove_observed_wire_behavior(workspace: Path, kind: str) -> None:
    data = manifest()
    data["sources"][0]["kind"] = kind
    claim = data["http_contracts"][0]["assertions"][0]
    claim.update(provenance="observed-traffic", validation_layer="wire")
    assert "provenance-mismatch" in {issue.code for issue in validate(data, workspace).issues}


@pytest.mark.parametrize(
    "change", ["unknown-scope", "question-reference", "question-affected", "conflict", "static"]
)
def test_readiness_cannot_override_material_unknowns(workspace: Path, change: str) -> None:
    data = observed_manifest(workspace)
    assert validate(data, workspace, require_ready=("http-assets",)).valid
    item = data["http_contracts"][0]
    if change == "unknown-scope":
        item["account_scope"] = "unknown"
    elif change.startswith("question-"):
        data["open_questions"] = [
            {
                "id": "q-capture",
                "question": "Unresolved capture difference",
                "affected_ids": ["http-assets"] if change == "question-affected" else [],
                "resolution_criterion": "Matching observed evidence",
                "blocks_readiness": True,
            }
        ]
        item["unresolved"] = ["q-capture"] if change == "question-reference" else []
    elif change == "conflict":
        item["conflicts"] = [
            {
                "topic": "heartbeat",
                "source_ids": ["source-client"],
                "material": True,
                "resolution": None,
            }
        ]
    elif change == "static":
        data["sources"][0].update(kind="public-client", scope="source-only")
        item["assertions"][0].update(provenance="public-client", validation_layer="client")
        fixture_path = workspace / "tests/fixtures/protocol/observation.json"
        fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
        fixture["provenance"] = "public-client"
        fixture_path.write_text(json.dumps(fixture), encoding="utf-8")
    assert "readiness-inconsistent" in {issue.code for issue in validate(data, workspace).issues}
    if change.startswith("question-"):
        data["open_questions"][0]["blocks_readiness"] = False
        assert validate(data, workspace, require_ready=("http-assets",)).valid
    elif change == "conflict":
        item["conflicts"][0]["resolution"] = "Resolved with matching observed evidence"
        assert validate(data, workspace, require_ready=("http-assets",)).valid


def test_missing_mode_is_never_eligible(workspace: Path) -> None:
    data = manifest()
    data["asset_observations"] = [
        {
            "id": "asset-btc",
            "symbol": "BTCUSDT",
            "market_status": "OPEN",
            "mode": "OPTION",
            "mode_status": "missing",
            "eligible": True,
            "timeframes": [],
            "payout": None,
            "doji_rule": None,
            "assertions": data["http_contracts"][0]["assertions"],
        }
    ]
    assert "eligibility-inconsistent" in {issue.code for issue in validate(data, workspace).issues}
    data["asset_observations"][0]["eligible"] = False
    assert validate(data, workspace).valid


@pytest.mark.parametrize("change", ["missing-method", "unknown-method", "missing-dimension"])
def test_coverage_matches_ast_and_all_six_dimensions(workspace: Path, change: str) -> None:
    data = manifest()
    if change == "missing-method":
        data["sdk_coverage"].pop(0)
    elif change == "unknown-method":
        data["sdk_coverage"][0]["method"] = "client.imaginary"
    else:
        data["sdk_coverage"][0]["dimensions"].pop()
    assert "coverage-incomplete" in {issue.code for issue in validate(data, workspace).issues}


def projection() -> dict[str, Any]:
    return {
        "scenario": "documentary observation",
        "source_ids": ["source-client"],
        "collected_at": "2026-11-13T12:00:00-03:00",
        "provenance": "public-client",
        "transformations": ["Remove private values"],
        "documentary_only": True,
        "projection": {"accountId": "account-demo-a", "interactionProof": "[REDACTED]"},
    }


@pytest.mark.parametrize(
    "path",
    [
        "tests/fixtures/protocol/missing.json",
        "../escape.json",
        "tests/fixtures/protocol/../../../escape.json",
    ],
)
def test_missing_and_escaping_fixture_paths_fail(workspace: Path, path: str) -> None:
    data = manifest()
    data["sources"][0]["fixture_path"] = path
    assert not validate(data, workspace).valid


def test_symlink_fixture_escape_is_rejected_before_reading(workspace: Path) -> None:
    outside = workspace / "outside.json"
    outside.write_text(json.dumps(projection()), encoding="utf-8")
    link = workspace / "tests/fixtures/protocol/link.json"
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("OS does not permit symlinks for this user")
    data = manifest()
    data["sources"][0]["fixture_path"] = "tests/fixtures/protocol/link.json"
    assert "fixture-path" in {issue.code for issue in validate(data, workspace).issues}


@pytest.mark.parametrize(
    "sensitive",
    [
        {"email": "person@example.invalid"},
        {"ip": "192.0.2.44"},
        {"token": "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.signaturevalue"},
        {"accountId": "12345678"},
        {"orderId": "550e8400-e29b-41d4-a716-446655440000"},
        {"interactionProof": "private-proof-value"},
        {"nonce": "private-nonce-value"},
        {"url": "https://example.invalid/ws?token=private-query-value"},
    ],
)
def test_fixture_secrets_fail_without_echoing_values(
    workspace: Path, sensitive: dict[str, str]
) -> None:
    data = manifest()
    data["sources"][0]["fixture_path"] = "tests/fixtures/protocol/observation.json"
    fixture = projection()
    fixture["projection"] = sensitive
    (workspace / "tests/fixtures/protocol/observation.json").write_text(
        json.dumps(fixture), encoding="utf-8"
    )
    result = validate(data, workspace)
    assert not result.valid
    report = str(result)
    for value in sensitive.values():
        assert value not in report
    assert "sensitive-value" in {issue.code for issue in result.issues}


def test_field_names_placeholders_and_stable_aliases_are_allowed(workspace: Path) -> None:
    data = manifest()
    data["sources"][0]["fixture_path"] = "tests/fixtures/protocol/observation.json"
    fixture = projection()
    fixture["projection"]["field_names"] = ["password", "token", "nonce", "interactionProof"]
    fixture["projection"]["url"] = "https://example.invalid/ws?token={token}"
    (workspace / "tests/fixtures/protocol/observation.json").write_text(
        json.dumps(fixture), encoding="utf-8"
    )
    assert validate(data, workspace).valid


def test_cli_invalid_data_and_readiness_use_nonzero_exit_and_safe_diagnostics(
    workspace: Path,
) -> None:
    data = manifest()
    data["http_contracts"][0]["unrecognized"] = "private-output-canary"
    path = workspace / "catalog.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    process = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools.validate_protocol_catalog",
            str(path),
            "--root",
            str(workspace),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert process.returncode == 1
    assert "private-output-canary" not in process.stdout + process.stderr
    assert "model-invalid" in process.stdout


def observed_manifest(workspace: Path) -> dict[str, Any]:
    data = manifest()
    source = data["sources"][0]
    source.update(
        kind="observed-traffic",
        scope="browser-demo",
        environments=["TEST"],
        modes=["OPTION"],
        fixture_path="tests/fixtures/protocol/observation.json",
    )
    item = data["http_contracts"][0]
    item["assertions"][0].update(provenance="observed-traffic", validation_layer="wire")
    item.update(
        unresolved=[],
        validation_status="verified",
        scope_evidenced=True,
        ready_for_integration=True,
        parameters={"query": False, "headers": False, "body": False},
        schemas={
            "response": {"type": "array", "items": {"type": "string"}},
            "errors": {"type": "object", "properties": {"code": {"type": "string"}}},
        },
    )
    data["open_questions"] = []
    fixture = projection()
    fixture["provenance"] = "observed-traffic"
    (workspace / "tests/fixtures/protocol/observation.json").write_text(
        json.dumps(fixture), encoding="utf-8"
    )
    return data


def test_complete_observed_contract_can_be_ready_without_claiming_python_support(
    workspace: Path,
) -> None:
    data = observed_manifest(workspace)
    assert validate(data, workspace, require_ready=("http-assets",)).valid


def complete_realtime(data: dict[str, Any]) -> dict[str, Any]:
    item = realtime(data)
    item.update(
        command="MESSAGE",
        direction="server-to-client",
        envelope="data.event/data.payload",
        schemas={"payload": {"type": "object"}, "errors": False},
        parameters={},
    )
    data["realtime_contracts"] = [item]
    return item


@pytest.mark.parametrize(
    "base",
    [
        "not-a-url",
        "/local/ws",
        "ftp://example.invalid/ws",
        "https:///ws",
        "https://example.invalid/ws?trace=public",
        "https://example.invalid/ws#fragment",
        "https://example.invalid:70000/ws",
    ],
)
def test_invalid_realtime_base_cannot_be_approved(workspace: Path, base: str) -> None:
    data = observed_manifest(workspace)
    item = complete_realtime(data)
    assert validate(data, workspace, require_ready=("stomp-graph",)).valid
    item["base"] = base
    result = validate(data, workspace, require_ready=("stomp-graph",))
    assert not result.valid
    assert "base-invalid" in {issue.code for issue in result.issues}


@pytest.mark.parametrize("scheme", ["http", "https", "ws", "wss"])
def test_explicit_realtime_transports_are_supported(workspace: Path, scheme: str) -> None:
    data = observed_manifest(workspace)
    complete_realtime(data)["base"] = scheme + "://example.invalid/ws"
    assert validate(data, workspace, require_ready=("stomp-graph",)).valid


@pytest.mark.parametrize("scope", ["source-only", "offline"])
def test_static_collection_scope_cannot_prove_live_traffic(workspace: Path, scope: str) -> None:
    data = observed_manifest(workspace)
    assert validate(data, workspace, require_ready=("http-assets",)).valid
    data["sources"][0]["scope"] = scope
    result = validate(data, workspace, require_ready=("http-assets",))
    assert not result.valid
    assert "provenance-mismatch" in {issue.code for issue in result.issues}
    assert "readiness-inconsistent" in {issue.code for issue in result.issues}


def test_client_reference_cannot_claim_an_evidenced_account_scope(workspace: Path) -> None:
    data = manifest()
    assert validate(data, workspace).valid
    data["http_contracts"][0]["scope_evidenced"] = True
    assert "scope-not-evidenced" in {issue.code for issue in validate(data, workspace).issues}


def test_synthetic_fixture_cannot_be_promoted_by_relabeling_source_and_claim(
    workspace: Path,
) -> None:
    data = observed_manifest(workspace)
    path = workspace / "tests/fixtures/protocol/observation.json"
    fixture = json.loads(path.read_text(encoding="utf-8"))
    fixture["provenance"] = "synthetic"
    path.write_text(json.dumps(fixture), encoding="utf-8")
    assert "provenance-mismatch" in {issue.code for issue in validate(data, workspace).issues}


@pytest.mark.parametrize("change", ["unknown-schema", "missing-error", "missing-parameters"])
def test_required_schema_unknowns_block_readiness(workspace: Path, change: str) -> None:
    data = observed_manifest(workspace)
    item = data["http_contracts"][0]
    if change == "unknown-schema":
        item["schemas"]["errors"] = "unknown"
    elif change == "missing-error":
        del item["schemas"]["errors"]
    else:
        item["parameters"] = {}
    assert "readiness-inconsistent" in {issue.code for issue in validate(data, workspace).issues}


@pytest.mark.parametrize(
    "shape",
    [{}, {"description": "Known response"}, {"type": "unknown"}, {"type": "array", "items": {}}],
)
def test_empty_or_description_only_schema_cannot_make_contract_ready(
    workspace: Path, shape: dict[str, Any]
) -> None:
    data = observed_manifest(workspace)
    data["http_contracts"][0]["schemas"]["response"] = shape
    assert "readiness-inconsistent" in {issue.code for issue in validate(data, workspace).issues}


@pytest.mark.parametrize("field", ["query", "headers", "body"])
def test_empty_parameter_map_is_not_evidence_of_no_parameters(workspace: Path, field: str) -> None:
    data = observed_manifest(workspace)
    data["http_contracts"][0]["parameters"][field] = {}
    assert "readiness-inconsistent" in {issue.code for issue in validate(data, workspace).issues}


@pytest.mark.parametrize(
    "schema",
    [
        True,
        False,
        {"type": "null"},
        {"type": "object", "properties": {}, "additionalProperties": False},
        {"enum": ["OPEN", "CLOSED"]},
    ],
)
def test_explicit_schema_constraints_remain_eligible_for_readiness(
    workspace: Path, schema: Any
) -> None:
    data = observed_manifest(workspace)
    data["http_contracts"][0]["schemas"]["response"] = schema
    assert validate(data, workspace, require_ready=("http-assets",)).valid


@pytest.mark.parametrize(
    "change",
    ["REAL", "TEST-and-REAL", "missing-environment", "missing-mode", "RETRACTION_DURATION"],
)
def test_readiness_is_limited_to_observed_source_environment_and_mode(
    workspace: Path, change: str
) -> None:
    data = observed_manifest(workspace)
    if change in {"REAL", "TEST-and-REAL"}:
        data["http_contracts"][0]["account_scope"] = change
    elif change == "missing-environment":
        data["sources"][0]["environments"] = []
    elif change == "missing-mode":
        data["sources"][0]["modes"] = []
    else:
        data["http_contracts"][0]["modes"] = [change]
    assert "readiness-inconsistent" in {issue.code for issue in validate(data, workspace).issues}


def test_browser_demo_source_cannot_claim_real_environment(workspace: Path) -> None:
    data = observed_manifest(workspace)
    data["http_contracts"][0]["ready_for_integration"] = False
    data["sources"][0]["environments"] = ["REAL"]
    assert "source-scope-inconsistent" in {issue.code for issue in validate(data, workspace).issues}


def test_modeless_entry_requires_evidenced_environment_without_inventing_mode(
    workspace: Path,
) -> None:
    data = observed_manifest(workspace)
    data["http_contracts"][0]["modes"] = []
    data["sources"][0]["modes"] = []
    assert validate(data, workspace, require_ready=("http-assets",)).valid


@pytest.mark.parametrize(
    "command,field", [("SEND", "body"), ("SEND", "payload"), ("MESSAGE", "payload")]
)
def test_realtime_readiness_preserves_command_specific_documented_body_shape(
    workspace: Path, command: str, field: str
) -> None:
    data = observed_manifest(workspace)
    item = realtime(data)
    item.update(
        command=command,
        schemas={field: {"type": "object"}, "errors": False},
        envelope="top-level object",
    )
    data["realtime_contracts"] = [item]
    assert validate(data, workspace, require_ready=("stomp-graph",)).valid


def test_public_contract_still_requires_evidence_for_every_declared_mode(workspace: Path) -> None:
    data = observed_manifest(workspace)
    data["http_contracts"][0].update(
        account_scope="public", modes=["OPTION", "RETRACTION_DURATION"]
    )
    assert "readiness-inconsistent" in {issue.code for issue in validate(data, workspace).issues}
    data["sources"][0]["modes"] = ["OPTION", "RETRACTION_DURATION"]
    assert validate(data, workspace, require_ready=("http-assets",)).valid


@pytest.mark.parametrize("kind", ["event", "rule", "extra-http"])
def test_any_ready_entry_rejects_declared_empty_schema(workspace: Path, kind: str) -> None:
    data = observed_manifest(workspace)
    if kind == "extra-http":
        data["http_contracts"][0]["schemas"]["request"] = {}
    else:
        item = deepcopy(data["http_contracts"][0])
        for field in ("origin", "method", "path", "auth", "parameters"):
            del item[field]
        item.update(id="entry-other", schemas={"payload": {}})
        if kind == "event":
            item.update(
                event_name="user_order", contract_ids=["http-assets"], envelope="top-level object"
            )
            data["application_events"] = [item]
        else:
            item.update(rule_type="eligibility", details={"rule": "OPEN and ACTIVE"})
            data["business_rules"] = [item]
    assert "readiness-inconsistent" in {issue.code for issue in validate(data, workspace).issues}


@pytest.mark.parametrize("field", ["payload", "response"])
def test_ready_application_event_requires_explicit_error_schema(
    workspace: Path, field: str
) -> None:
    data = observed_manifest(workspace)
    item = deepcopy(data["http_contracts"][0])
    for attribute in ("origin", "method", "path", "auth", "parameters"):
        del item[attribute]
    item.update(
        id="event-order",
        event_name="user_order",
        contract_ids=["http-assets"],
        envelope="top-level object",
        schemas={field: {"type": "object"}},
    )
    data["application_events"] = [item]
    assert "readiness-inconsistent" in {issue.code for issue in validate(data, workspace).issues}
    item["schemas"]["errors"] = False
    assert validate(data, workspace, require_ready=("event-order",)).valid


def test_message_body_does_not_replace_incoming_payload_definition(workspace: Path) -> None:
    data = observed_manifest(workspace)
    item = realtime(data)
    item.update(
        command="MESSAGE",
        schemas={"body": {"type": "object"}, "errors": False},
        envelope="top-level object",
    )
    data["realtime_contracts"] = [item]
    assert "readiness-inconsistent" in {issue.code for issue in validate(data, workspace).issues}


def test_different_versions_with_conflicting_claims_require_explicit_conflict(
    workspace: Path,
) -> None:
    data = manifest()
    other_source = deepcopy(data["sources"][0])
    other_source.update(id="source-other", client_version="client-v2")
    data["sources"].append(other_source)
    claim = deepcopy(data["http_contracts"][0]["assertions"][0])
    claim.update(statement="Different route definition", source_ids=["source-other"])
    data["http_contracts"][0]["assertions"].append(claim)
    assert "conflict-undocumented" in {issue.code for issue in validate(data, workspace).issues}
    data["http_contracts"][0]["conflicts"] = [
        {
            "topic": "route",
            "source_ids": ["source-client", "source-other"],
            "material": True,
            "resolution": None,
        }
    ]
    assert validate(data, workspace).valid


def test_directory_junction_escape_is_rejected(workspace: Path) -> None:
    # Junction creation on Windows requires no symbolic-link privilege.
    if sys.platform != "win32":
        pytest.skip("Windows-specific junction regression")
    winapi = importlib.import_module("_winapi")
    outside = workspace / "outside"
    outside.mkdir()
    (outside / "observation.json").write_text(json.dumps(projection()), encoding="utf-8")
    link = workspace / "tests/fixtures/protocol/junction"
    winapi.CreateJunction(str(outside), str(link))
    data = manifest()
    data["sources"][0]["fixture_path"] = "tests/fixtures/protocol/junction/observation.json"
    assert "fixture-path" in {issue.code for issue in validate(data, workspace).issues}


@pytest.mark.parametrize("redirected", ["tests/fixtures/protocol", "tests/fixtures", "tests"])
def test_junction_replacing_trusted_fixture_root_never_reads_external_files(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, redirected: str
) -> None:
    if sys.platform != "win32":
        pytest.skip("Windows-specific junction regression")
    outside = workspace.parent / (workspace.name + "-outside")
    outside.mkdir()
    source_dir = workspace / redirected
    source_dir.rename(workspace / "original-fixture-root")
    importlib.import_module("_winapi").CreateJunction(str(outside), str(source_dir))
    original_read = Path.read_text
    external_reads: list[Path] = []

    def guarded_read(path: Path, *args: Any, **kwargs: Any) -> str:
        if path.resolve().is_relative_to(outside.resolve()):
            external_reads.append(path)
            raise AssertionError("External fixture was read")
        return original_read(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", guarded_read)
    data = manifest()
    data["sources"][0]["fixture_path"] = "tests/fixtures/protocol/external.json"
    assert "fixture-path" in {issue.code for issue in validate(data, workspace).issues}
    assert external_reads == []


def test_hostile_model_key_id_and_reference_never_appear_in_diagnostics(workspace: Path) -> None:
    data = manifest()
    canary = "private-model-canary@example.invalid"
    data["http_contracts"][0][canary] = canary
    data["http_contracts"][0]["id"] = canary
    data["http_contracts"][0]["unresolved"] = [canary]
    result = validate(data, workspace)
    assert not result.valid
    assert canary not in str(result)


@pytest.mark.parametrize(
    "sensitive",
    [
        {"url": "https://example.invalid/orders/1234567890"},
        {"id": 1234567890},
        {"receipt": "private-receipt-value"},
        {"text": "IPv6 2001:db8::1"},
        {"url": "https://example.invalid/ws?auth=private-auth-value"},
        {"url": "https://example.invalid/ws#access_token=private-fragment-value"},
        {"url": "https://example.invalid/ws?X-Amz-Signature=private-signed-value"},
        {"text": "Authorization: Bearer private-header-value"},
        {"brokerOrderId": "9876543210"},
        {"message-id": "private-message-id"},
        {"headers": {"X-API-Key": "private-api-key"}},
        {"text": "Cookie: session=private-session-value"},
        {"text": "Set-Cookie: session=private-session-value; HttpOnly"},
    ],
)
def test_additional_private_identifiers_are_rejected(
    workspace: Path, sensitive: dict[str, Any]
) -> None:
    data = manifest()
    data["sources"][0]["fixture_path"] = "tests/fixtures/protocol/observation.json"
    fixture = projection()
    fixture["projection"] = sensitive
    (workspace / "tests/fixtures/protocol/observation.json").write_text(
        json.dumps(fixture), encoding="utf-8"
    )
    assert "sensitive-value" in {issue.code for issue in validate(data, workspace).issues}


def test_schema_id_field_and_documentary_contract_ids_remain_public(workspace: Path) -> None:
    data = manifest()
    data["sources"][0]["fixture_path"] = "tests/fixtures/protocol/observation.json"
    data["http_contracts"][0]["schemas"]["response"] = {
        "properties": {"id": {"type": "string", "description": "Broker ID replaced by alias"}}
    }
    fixture = projection()
    fixture["projection"]["catalog_inventory"] = [{"id": "http-assets"}]
    (workspace / "tests/fixtures/protocol/observation.json").write_text(
        json.dumps(fixture), encoding="utf-8"
    )
    assert validate(data, workspace).valid


def test_sensitive_header_and_id_field_names_with_safe_structure_remain_valid(
    workspace: Path,
) -> None:
    data = manifest()
    data["sources"][0]["fixture_path"] = "tests/fixtures/protocol/observation.json"
    fixture = projection()
    fixture["projection"].update(
        {
            "field_names": ["brokerOrderId", "message-id", "X-API-Key", "Cookie"],
            "brokerOrderId": "order-demo-a",
            "message-id": "{messageId}",
            "headers": {"X-API-Key": "[REDACTED]", "Cookie": {"type": "string"}},
            "description": "Cookie: [REDACTED]",
        }
    )
    (workspace / "tests/fixtures/protocol/observation.json").write_text(
        json.dumps(fixture), encoding="utf-8"
    )
    assert validate(data, workspace).valid


@pytest.mark.parametrize(
    "extra",
    [
        ',"duplicate":"private-hidden-value","duplicate":"[REDACTED]"',
        ',"nonfinite":NaN',
    ],
)
def test_ambiguous_or_non_json_document_content_is_rejected(workspace: Path, extra: str) -> None:
    module = importlib.import_module("tools.validate_protocol_catalog")
    path = workspace / "catalog.json"
    path.write_text(json.dumps(manifest())[:-1] + extra + "}", encoding="utf-8")
    result = module.validate_catalog(path, workspace)
    assert not result.valid
    assert "private-hidden-value" not in str(result)
    assert "catalog-unreadable" in {issue.code for issue in result.issues}
