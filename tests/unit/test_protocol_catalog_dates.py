"""Documentary collection dates use the same textual contract as JSON Schema."""

import json
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from tools.protocol_catalog_models import Catalog, ProjectionFixture, Source
from tools.validate_protocol_catalog import validate_catalog

ROOT = Path(__file__).resolve().parents[2]
DateModel = type[Source] | type[ProjectionFixture]
MODELS = (Source, ProjectionFixture)


def date_payload(model: DateModel) -> dict[str, object]:
    if model is Source:
        return {
            "id": "source-example",
            "locator": "https://example.invalid/client.js",
            "collected_at": "2026-11-13T12:00:00-03:00",
            "collection_method": "offline example",
            "client_version": None,
            "content_hash": None,
            "kind": "synthetic",
            "scope": "offline",
            "fixture_path": None,
        }
    return {
        "scenario": "offline example",
        "source_ids": ["source-example"],
        "collected_at": "2026-11-13T12:00:00-03:00",
        "provenance": "synthetic",
        "transformations": ["fictitious data"],
        "documentary_only": True,
        "projection": {"status": "OPEN"},
    }


def catalog_payload(source: object) -> dict[str, object]:
    return {
        "schema_version": "1.0",
        "sources": [source],
        "http_contracts": [],
        "realtime_contracts": [],
        "application_events": [],
        "business_rules": [],
        "asset_observations": [],
        "sdk_coverage": [],
        "open_questions": [],
        "adjacent_features": [],
    }


@pytest.mark.parametrize("model", MODELS)
@pytest.mark.parametrize(
    "value",
    [
        1794600000,
        1794600000.25,
        True,
        False,
        date(2026, 11, 13),
        datetime(2026, 11, 13, 12, tzinfo=UTC),
        datetime(2026, 11, 13, 12),
        b"2026-11-13T12:00:00Z",
    ],
)
def test_collected_at_rejects_non_text_in_python_mappings(model: DateModel, value: object) -> None:
    payload = date_payload(model)
    payload["collected_at"] = value
    with pytest.raises(ValidationError):
        model.model_validate(payload)


@pytest.mark.parametrize("model", MODELS)
@pytest.mark.parametrize("value", [1794600000, 1794600000.25, True, False])
def test_collected_at_rejects_non_text_in_json(model: DateModel, value: object) -> None:
    payload = date_payload(model)
    payload["collected_at"] = value
    with pytest.raises(ValidationError):
        model.model_validate_json(json.dumps(payload))


@pytest.mark.parametrize("model", MODELS)
@pytest.mark.parametrize("json_input", [False, True])
@pytest.mark.parametrize(
    "value",
    [
        "1794600000",
        "1794600000.25",
        "2026-11-13",
        "2026-11-13T12:00:00",
        "2026-11-13 12:00:00-03:00",
        "20261113T120000-0300",
        "2026-11-13T25:00:00Z",
    ],
)
def test_collected_at_requires_iso_date_time_with_timezone(
    model: DateModel, json_input: bool, value: str
) -> None:
    payload = date_payload(model)
    payload["collected_at"] = value
    with pytest.raises(ValidationError):
        if json_input:
            model.model_validate_json(json.dumps(payload))
        else:
            model.model_validate(payload)


@pytest.mark.parametrize("model", MODELS)
@pytest.mark.parametrize("json_input", [False, True])
@pytest.mark.parametrize(
    "value, expected",
    [
        ("2026-11-13T12:00:00-03:00", "2026-11-13T12:00:00-03:00"),
        ("2026-11-13T15:00:00Z", "2026-11-13T15:00:00+00:00"),
        ("2026-11-13t15:00:00z", "2026-11-13T15:00:00+00:00"),
        ("2026-11-13T12:00:00.123+05:30", "2026-11-13T12:00:00.123000+05:30"),
    ],
)
def test_collected_at_accepts_timezone_aware_date_time_text(
    model: DateModel, json_input: bool, value: str, expected: str
) -> None:
    payload = date_payload(model)
    payload["collected_at"] = value
    parsed = (
        model.model_validate_json(json.dumps(payload))
        if json_input
        else model.model_validate(payload)
    )
    assert parsed.collected_at.isoformat() == expected
    assert isinstance(parsed.model_dump(mode="json")["collected_at"], str)


@pytest.mark.parametrize("model", MODELS)
def test_validated_date_models_remain_reusable(model: DateModel) -> None:
    parsed = model.model_validate(date_payload(model))
    assert model.model_validate(parsed) is parsed


def test_catalog_reuses_validated_source_without_rejecting_its_internal_datetime() -> None:
    source = Source.model_validate(date_payload(Source))
    catalog = Catalog.model_validate(catalog_payload(source))
    assert catalog.sources[0] is source


@pytest.mark.parametrize("model", MODELS)
def test_date_schema_requires_textual_date_time(model: DateModel) -> None:
    field = model.model_json_schema()["properties"]["collected_at"]
    assert field["type"] == "string"
    assert field["format"] == "date-time"


@pytest.mark.parametrize("model", MODELS)
def test_invalid_date_diagnostics_do_not_echo_input(model: DateModel) -> None:
    canary = "private-collected-at-canary"
    payload = date_payload(model)
    payload["collected_at"] = canary
    with pytest.raises(ValidationError) as caught:
        model.model_validate(payload)
    assert canary not in str(caught.value)
    assert canary not in json.dumps(
        caught.value.errors(include_input=False, include_context=False, include_url=False)
    )


@pytest.mark.parametrize("target", ["source", "fixture"])
def test_catalog_verifier_rejects_epoch_dates_in_sources_and_fixtures(
    tmp_path: Path, target: str
) -> None:
    source = date_payload(Source)
    fixture = date_payload(ProjectionFixture)
    if target == "source":
        source["collected_at"] = 1794600000
    else:
        source["fixture_path"] = "tests/fixtures/protocol/example.json"
        fixture["collected_at"] = 1794600000
        fixture_path = tmp_path / "tests/fixtures/protocol/example.json"
        fixture_path.parent.mkdir(parents=True)
        fixture_path.write_text(json.dumps(fixture), encoding="utf-8")
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps(catalog_payload(source)), encoding="utf-8")
    result = validate_catalog(path, tmp_path)
    expected = "model-invalid" if target == "source" else "fixture-invalid"
    assert expected in {issue.code for issue in result.issues}


def test_committed_documentary_dates_follow_the_textual_contract() -> None:
    catalog = Catalog.model_validate_json(
        (ROOT / "docs/protocol/catalog.json").read_text(encoding="utf-8")
    )
    for source in catalog.sources:
        if source.fixture_path is not None:
            ProjectionFixture.model_validate_json(
                (ROOT / source.fixture_path).read_text(encoding="utf-8")
            )
