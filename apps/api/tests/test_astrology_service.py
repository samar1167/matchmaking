import json
from datetime import date, time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from django.conf import settings

from matchmaking.astrology_service import AstrologyService
from matchmaking.searie.payload import build_searie_payload


def test_make_request_requires_dilaanu_base_url(monkeypatch):
    monkeypatch.setattr(settings, "DILAANU_BASE_URL", "")

    with pytest.raises(Exception, match="DILAANU_BASE_URL is not configured"):
        AstrologyService.make_request("detailed-compatibility/", {"user": {}, "matches": []})


def test_make_request_requires_absolute_dilaanu_base_url(monkeypatch):
    monkeypatch.setattr(settings, "DILAANU_BASE_URL", "dilaanupro.com")

    with pytest.raises(Exception, match="DILAANU_BASE_URL must include http:// or https://"):
        AstrologyService.make_request("detailed-compatibility/", {"user": {}, "matches": []})


@pytest.fixture
def lustr_result():
    return {
        "summaryTime": {
            "total_relationship": 58, "longterm_happiness": 128, "waity": 80,
            "karmic_glue": 27, "sex_rsc": 67, "sex_total": 46, "core_connection": 27,
            "hidden_strength_weakness": 48, "soulmate_indicators": 38, "habits": 76,
            "karmic_baggage": 91, "yoni_avg": 75, "yoni_lg": 75, "breakup_meter": 61,
            "fate_denies": 0,
        },
        "summaryNoTime": {
            "total_relationship": 52, "durability": 131, "compatibility": 0,
            "sex_rsc": 70, "sex_total": 42, "yoni_mo": 75, "breakup_meter": 67,
            "fate_denies": 0,
        },
        "dealmakers": {
            "dealmaker": 5, "dealbreaker": 4,
            "items": [
                {"title": "Relationship Material", "text": "Dealmaker text"},
                {"title": "Wild Horses", "text": "Dealbreaker text"},
            ],
        },
        "waity": [{"house": "1st House: Soulmates", "points": 2.5}, {"house": "House IV", "points": 0}],
        "ancientMethods": {"mo": 28.5, "lg": 27.0, "total": 27.9},
        "bsoyl": False,
    }


@pytest.mark.parametrize(
    ("owner_time", "target_time", "chart_type"),
    [(time(9), time(15), "T"), (None, time(15), "NT"), (time(9), None, "NT")],
)
def test_lustr_compatibility_selects_summary_and_builds_searie_payload(
    monkeypatch, lustr_result, owner_time, target_time, chart_type,
):
    def person(name, gender, birth_time):
        return SimpleNamespace(
            name=name, gender=gender, time_of_birth=birth_time, date_of_birth=date(1990, 1, 1),
            latitude=None, longitude=None, timezone=None,
        )

    def make_request(endpoint, data):
        assert endpoint == "lustr-compatibility/"
        assert data["user"]["timeUnknown"] is (owner_time is None)
        target_birth, = data["matches"]
        assert target_birth["timeUnknown"] is (target_time is None)
        return Mock(ok=True, json=lambda: {
            "success": True,
            "result": {
                "user_matches": [
                    {"id": "other-match", "result": {}},
                    {"id": target_birth["id"], "result": lustr_result},
                ],
            },
        })

    monkeypatch.setattr(AstrologyService, "make_request", make_request)
    owner, target = person("Ben", "male", owner_time), person("Anna", "female", target_time)
    compatibility = AstrologyService.get_compatibility(owner, target)
    stored = compatibility["api_response"]
    assert stored["chart_type"] == chart_type
    assert stored["dilaanu"] == lustr_result
    assert stored["dealmaker_total"] == 5
    assert stored["dealbreaker_total"] == 4
    assert stored["dealmakers"] == ["Relationship Material"]
    assert stored["dealbreakers"] == ["Wild Horses"]

    scores = stored["scores"]
    if chart_type == "T":
        assert compatibility["overall_score"] == 58
        assert compatibility["compatibility"] == 27
        assert compatibility["durability"] == 131
        assert compatibility["chemistry"] == 38
        assert compatibility["destiny"] == 27
        assert compatibility["friendship"] == 76
        assert compatibility["waity"] == 80
        assert compatibility["sizzle"] == 67
        assert compatibility["obstacles"] == 61
        assert compatibility["description"] == ""
        assert scores == {
            "total_relationship": 58, "long_term": 128, "waity": 80, "chemistry": 38,
            "habits_schedules": 76, "karmic_baggage_difference": 91,
            "karmic_glue": {"percent": 27}, "core_connection": {"total_percent": 27},
            "hsw": {"percent": 48}, "waity_houses": [{"house": 1, "score": 2.5}, {"house": 4, "score": 0}],
            "sizzle": {"raw": 67, "long_term": 46, "best_sex_checkmark": False},
            "obstacles": {"breakup_meter": 61, "fate_denies": 0},
            "yoni": {"total": 75, "lagna": 75},
            "ancient_method": {"moon": 28.5, "lagna": 27.0, "total": 27.9},
        }
    else:
        assert compatibility["overall_score"] == 52
        assert compatibility["compatibility"] == 0
        assert compatibility["durability"] == 131
        assert compatibility["chemistry"] is None
        assert compatibility["destiny"] is None
        assert compatibility["friendship"] is None
        assert compatibility["waity"] is None
        assert compatibility["sizzle"] == 70
        assert compatibility["obstacles"] == 67
        assert "birth time is missing" in compatibility["description"]
        assert scores == {
            "total_relationship": 52, "durability": 131, "compatibility": 0,
            "sizzle": {"raw": 70, "long_term": 42, "best_sex_checkmark": False},
            "obstacles": {"breakup_meter": 67, "fate_denies": 0}, "yoni": {"moon": 75},
        }

    owner.time_of_birth = None if owner_time else time(9)
    target.time_of_birth = None if target_time else time(15)
    score = SimpleNamespace(
        user=owner, api_response=json.loads(json.dumps(stored)), get_match_target=lambda: target,
    )
    payload = build_searie_payload(score, relationship_context="dating")
    assert payload["chart_type"] == chart_type
    assert payload["scores"] == scores
    assert payload["person_a"]["name"] == "Anna"
    assert payload["person_a"]["birth_time_known"] is (target_time is not None)
    assert payload["person_b"]["birth_time_known"] is (owner_time is not None)
    assert payload["dealmaker_total"] == 5
    assert "dilaanu" not in payload


def test_lustr_compatibility_rejects_missing_selected_summary():
    response = {
        "result": {"user_matches": [
            {"id": "target", "result": {"summaryNoTime": {"total_relationship": 52}}},
        ]},
    }
    assert AstrologyService._get_lustr_compatibility_data(response, "target", timed=True) is None
