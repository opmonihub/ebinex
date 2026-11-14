"""Scope annotations must not promote browser evidence to native readiness."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from tools.protocol_catalog_models import OpenQuestion, SdkCoverage, Source
from tools.validate_protocol_catalog import validate_catalog

ROOT = Path(__file__).resolve().parents[2]


def test_documented_direct_validator_command_works_from_repository_root() -> None:
    result = subprocess.run(
        [sys.executable, "tools/validate_protocol_catalog.py", "--check-schema"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_native_read_only_evidence_is_a_valid_source_without_promoting_sdk() -> None:
    result = validate_catalog(ROOT / "docs/protocol/catalog.json", ROOT)
    assert result.valid, [(issue.path, issue.code) for issue in result.issues]


def test_native_demo_order_evidence_is_distinct_from_read_only_or_browser_sources() -> None:
    source = Source.model_validate(
        {
            "id": "capture-native-demo-once",
            "locator": "docs/protocol/native-sdk-demo-order-report.json",
            "collected_at": "2026-11-14T11:26:25Z",
            "collection_method": "One explicit native TEST order with exact history correlation",
            "client_version": None,
            "content_hash": None,
            "kind": "observed-traffic",
            "scope": "native-demo",
            "fixture_path": None,
            "environments": ["TEST"],
            "modes": ["OPTION"],
        }
    )
    assert source.scope == "native-demo"


def test_question_can_separate_native_m1_gate_from_unrelated_modes() -> None:
    question = OpenQuestion(
        id="q-proof",
        question="Supported native authorization?",
        affected_ids=("native-order-readiness",),
        resolution_criterion="Native evidence, not browser replay",
        blocks_readiness=True,
        scopes=("TEST/OPTION/M1",),
    )
    assert question.scopes == ("TEST/OPTION/M1",)
    with pytest.raises(ValidationError):
        OpenQuestion.model_validate({**question.model_dump(), "scopes": ["ALL"]})


def test_method_scope_gaps_preserve_legacy_environment_mode_dimensions() -> None:
    coverage = SdkCoverage(
        method="orders.place",
        contract_ids=("native-order-readiness",),
        gap="Native proof is unresolved",
        dimensions=(),
        scoped_gaps={"TEST/OPTION/M1": "Proof gate", "REAL": "Outside this change"},
    )
    assert coverage.scoped_gaps["TEST/OPTION/M1"] == "Proof gate"
    assert coverage.scoped_gaps["REAL"] == "Outside this change"


def test_catalog_classifies_every_gap_without_removing_original_dimensions() -> None:
    data = json.loads((ROOT / "docs/protocol/catalog.json").read_text(encoding="utf-8"))
    questions = {item["id"]: item for item in data["open_questions"]}
    assert questions["q-interaction-proof"]["scopes"] == ["TEST/OPTION/M1"]
    assert "TEST/OPTION/M1" not in questions["q-order-variants"]["scopes"]
    assert all(item["scopes"] for item in questions.values())
    for item in data["sdk_coverage"]:
        assert len(item["dimensions"]) == 6
        assert "TEST/OPTION/M1" in item["scoped_gaps"]
        assert "REAL" in item["scoped_gaps"]
