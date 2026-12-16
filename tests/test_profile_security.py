"""Tests for profile-conditional security rules.

The profile-security-app fixture has a SecurityConfig where the docs
and actuator rules only exist in one branch of a prod/dev if/else, so
a scan must record the branch condition on each rule instead of
reporting the two branches as overlapping rules.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from spring_graph.cli import main
from spring_graph.graph import build_db, open_db
from spring_graph.query import condition_label, security_rules
from spring_graph.spring_extract import scan_repository

FIXTURE = Path(__file__).parent / "fixtures" / "profile-security-app"

PROD = {"kind": "profile", "profiles": ["prod"], "negated": False}
NOT_PROD = {"kind": "profile", "profiles": ["prod"], "negated": True}
STAGING = {"kind": "profile", "profiles": ["staging"], "negated": False}


@pytest.fixture(scope="module")
def scanned():
    """Scan the profile fixture once for the fixture based tests."""
    return scan_repository(FIXTURE)


@pytest.fixture
def profile_db(tmp_path, monkeypatch, scanned):
    """Build the profile fixture graph at the default db location."""
    monkeypatch.chdir(tmp_path)
    db_path = tmp_path / ".springgraph" / "springgraph.db"
    build_db(db_path, scanned["nodes"], scanned["edges"],
             files=scanned["files"])
    return db_path


def _rule_by_qn(scanned, qualified_name):
    for node in scanned["nodes"]:
        if node["kind"] == "security_rule" \
                and node["qualified_name"] == qualified_name:
            return node
    return None


def _rules_by_qn(scanned):
    return {node["qualified_name"]: node for node in scanned["nodes"]
            if node["kind"] == "security_rule"}


def test_fixture_scans_five_files(scanned):
    assert len(scanned["files"]) == 5
    assert len([n for n in scanned["nodes"]
                if n["kind"] == "security_rule"]) == 7
    assert len([n for n in scanned["nodes"]
                if n["kind"] == "endpoint"]) == 5


def test_then_branch_rules_carry_prod_condition(scanned):
    rules = _rules_by_qn(scanned)
    docs_admin = rules["* /api-docs/**:hasRole('ADMIN')"]
    assert docs_admin["extra"]["conditions"] == [PROD]
    actuator_deny = rules["* /actuator/**:denyAll"]
    assert actuator_deny["extra"]["conditions"] == [PROD]


def test_else_branch_rules_carry_not_prod_condition(scanned):
    rules = _rules_by_qn(scanned)
    docs_public = rules["* /api-docs/**:permitAll"]
    assert docs_public["extra"]["conditions"] == [NOT_PROD]
    actuator_public = rules["* /actuator/**:permitAll"]
    assert actuator_public["extra"]["conditions"] == [NOT_PROD]


def test_direct_matches_profiles_condition(scanned):
    rules = _rules_by_qn(scanned)
    staging = rules["* /api/staging/**:permitAll"]
    assert staging["extra"]["conditions"] == [STAGING]


def test_unconditional_rules_have_no_condition(scanned):
    rules = _rules_by_qn(scanned)
    public = rules["* /api/public/**:permitAll"]
    assert public["extra"]["conditions"] == []
    catch_all = rules["* /**:authenticated"]
    assert catch_all["extra"]["conditions"] == []


def test_condition_label():
    assert condition_label([]) is None
    assert condition_label([PROD]) == "prod only"
    assert condition_label([NOT_PROD]) == "not prod"
    assert condition_label([STAGING]) == "staging only"
    assert condition_label([PROD, STAGING]) == "prod only and staging only"
    assert condition_label(
        [{"kind": "text", "text": "featureOn", "negated": False}]) == "featureOn"
    assert condition_label(
        [{"kind": "text", "text": "featureOn", "negated": True}]) == "not (featureOn)"


def test_security_command_shows_conditions(profile_db, capsys):
    assert main(["security"]) == 0
    out = capsys.readouterr().out
    assert "hasRole('ADMIN') [prod only]" in out
    assert "denyAll [prod only]" in out
    assert "permitAll (public) [not prod]" in out
    assert "permitAll (public) [staging only]" in out
    assert "GET /api-docs/swagger-ui" in out
    assert "GET /actuator/health" in out


def test_security_json_carries_conditions(profile_db, capsys):
    assert main(["security", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert len(data) == 7
    by_qn = {item["qualified_name"]: item for item in data}
    assert by_qn["* /api-docs/**:hasRole('ADMIN')"]["conditions"] == [PROD]
    assert by_qn["* /api-docs/**:hasRole('ADMIN')"]["condition"] == "prod only"
    assert by_qn["* /api-docs/**:permitAll"]["conditions"] == [NOT_PROD]
    assert by_qn["* /api-docs/**:permitAll"]["condition"] == "not prod"
    assert by_qn["* /api/public/**:permitAll"]["conditions"] == []
    assert by_qn["* /api/public/**:permitAll"]["condition"] is None


def test_endpoint_matching_carries_conditions(profile_db):
    conn = open_db(profile_db)
    try:
        rules = security_rules(conn)
    finally:
        conn.close()
    seen = [(e["http_method"], e["path"]) for r in rules
            for e in r["endpoints"]]
    assert len(seen) == len(set(seen)) == 5
    by_qn = {r["qualified_name"]: r for r in rules}
    docs_rule = by_qn["* /api-docs/**:hasRole('ADMIN')"]
    assert ("GET", "/api-docs/swagger-ui") in {
        (e["http_method"], e["path"]) for e in docs_rule["endpoints"]}
    assert docs_rule["condition"] == "prod only"
    actuator_rule = by_qn["* /actuator/**:denyAll"]
    assert ("GET", "/actuator/health") in {
        (e["http_method"], e["path"]) for e in actuator_rule["endpoints"]}
    assert actuator_rule["condition"] == "prod only"
    staging_rule = by_qn["* /api/staging/**:permitAll"]
    assert ("GET", "/api/staging/ping") in {
        (e["http_method"], e["path"]) for e in staging_rule["endpoints"]}
    assert staging_rule["condition"] == "staging only"
