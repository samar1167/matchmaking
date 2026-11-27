"""Convert a stored Dilaanu compatibility result into SEARIE's payload."""

from __future__ import annotations

import re
from typing import Any

from django.core.exceptions import ValidationError


T_ONLY_SCORES = {
    "long_term", "waity", "waity_houses", "karmic_glue", "core_connection",
    "chemistry", "hsw", "habits_schedules", "yoni", "ancient_method", "modern_method",
}

# The Lustr response mixes both kinds of entries without labelling each one.
# These titles come from the SEARIE deal catalog.
DEALMAKER_TITLES = {
    "Birds of a Feather", "Karmic Glue", "Wind Beneath My Wings", "The Secret Sauce",
    "You Complete Me", "Sugar and Spice", "Let's Hang Out Together", "You Light Up My Life",
    "The Whole Enchilada", "Relationship Material", "Butterflies", "Sizzle!",
    "Let's Get Serious", "Perfect Arrangement", "A Serious Man", "Happy Together", "Honey, Honey",
}
DEALBREAKER_TITLES = {
    "Apple of Discord", "Total Eclipse of the Heart", "Fatal Attraction", "Bad Influence",
    "Storms Ahead!", "Agree to Disagree", "Bad Romance", "Out of Tune", "The Seven Year Itch",
    "Wild Horses", "Just Friends?", "Dry Spell", "Health Problems", "What Are We Doing?",
    "Unfeasible", "Poles Apart", "Obstacles", "No Juice",
}
ROMAN_HOUSES = ("I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII")


def _mapped_fields(source: dict[str, Any], **fields: str) -> dict[str, Any]:
    return {
        target: source[key]
        for target, key in fields.items()
        if source.get(key) is not None
    }


def _house_number(label: str) -> int | None:
    ordinal = re.match(r"^(\d{1,2})(?:st|nd|rd|th) House\b", label)
    if ordinal and 1 <= int(ordinal[1]) <= 12:
        return int(ordinal[1])
    prefix, _, numeral = label.partition(" ")
    if prefix == "House" and numeral in ROMAN_HOUSES:
        return ROMAN_HOUSES.index(numeral) + 1
    return None


def normalize_lustr_result(
    result: dict[str, Any], summary: dict[str, Any], *, timed: bool,
) -> dict[str, Any]:
    """Store SEARIE-shaped scores alongside the complete result for this pair."""
    scores = _mapped_fields(summary, total_relationship="total_relationship")
    groups = {
        "sizzle": {
            **_mapped_fields(summary, raw="sex_rsc", long_term="sex_total"),
            **_mapped_fields(result, best_sex_checkmark="bsoyl"),
        },
        "obstacles": _mapped_fields(
            summary, breakup_meter="breakup_meter", fate_denies="fate_denies",
        ),
    }
    if timed:
        scores.update(_mapped_fields(
            summary, long_term="longterm_happiness", waity="waity",
            chemistry="soulmate_indicators",
            habits_schedules="habits", karmic_baggage_difference="karmic_baggage",
        ))
        groups.update(
            karmic_glue=_mapped_fields(summary, percent="karmic_glue"),
            core_connection=_mapped_fields(summary, total_percent="core_connection"),
            hsw=_mapped_fields(summary, percent="hidden_strength_weakness"),
            yoni=_mapped_fields(summary, total="yoni_avg", lagna="yoni_lg", moon="yoni_mo"),
            ancient_method=_mapped_fields(
                result.get("ancientMethods") or {}, moon="mo", lagna="lg", total="total",
            ),
        )
        houses = []
        for item in result.get("waity") or []:
            number = _house_number(item.get("house") or "")
            if number is not None and item.get("points") is not None:
                houses.append({"house": number, "score": item["points"]})
        if houses:
            scores["waity_houses"] = houses
    else:
        scores.update(_mapped_fields(summary, compatibility="compatibility", durability="durability"))
        groups["yoni"] = _mapped_fields(summary, moon="yoni_mo")

    scores.update({key: value for key, value in groups.items() if value})
    deals = result.get("dealmakers") or {}
    stored = {
        "chart_type": "T" if timed else "NT",
        "scores": scores,
        "dilaanu": result,
        **_mapped_fields(deals, dealmaker_total="dealmaker", dealbreaker_total="dealbreaker"),
    }
    items = deals.get("items") or []
    for key, titles in (("dealmakers", DEALMAKER_TITLES), ("dealbreakers", DEALBREAKER_TITLES)):
        entries = [
            {"title": item["title"], "points": item["points"]}
            if item.get("points") is not None else item["title"]
            for item in items
            if item.get("title") in titles
        ]
        if entries:
            stored[key] = entries
    return stored


def _birth_time_known(person: Any) -> bool:
    value = getattr(person, "time_of_birth", None)
    return bool(value and (value.hour, value.minute, value.second) != (0, 0, 0))


def _sex(person: Any) -> str | None:
    gender = (getattr(person, "gender", "") or "").lower()
    return {"female": "F", "male": "M"}.get(gender)


def _name(person: Any) -> str:
    if hasattr(person, "user"):
        return person.user.get_full_name() or person.user.username
    return person.name


def _person_payload(person: Any) -> dict[str, Any]:
    sex = _sex(person)
    if not sex:
        raise ValidationError("Both people need a recorded gender before starting a SEARIE reading.")
    return {"name": _name(person), "sex": sex, "birth_time_known": _birth_time_known(person)}


def _copy_if_present(source: dict[str, Any], destination: dict[str, Any], key: str) -> None:
    value = source.get(key)
    if value is not None:
        destination[key] = value


def _sizzle(source: dict[str, Any]) -> dict[str, Any] | None:
    value = source.get("sizzle")
    if isinstance(value, dict):
        return value
    return _mapped_fields(source, raw="sex_rsc", long_term="sex_total") or None


def _legacy_scores(source: dict[str, Any], chart_type: str) -> dict[str, Any]:
    scores = _mapped_fields(source, total_relationship="total_relationship")
    chart_keys = ("compatibility", "durability") if chart_type == "NT" else T_ONLY_SCORES
    for key in chart_keys:
        _copy_if_present(source, scores, key)
    sizzle = _sizzle(source)
    if sizzle:
        scores["sizzle"] = sizzle
    for key in ("danger_meter", "karmic_baggage_difference", "obstacles"):
        _copy_if_present(source, scores, key)
    return scores


def build_searie_payload(compatibility_score: Any, *, relationship_context: str,
                         relationship_notes: str = "") -> dict[str, Any]:
    """Build a conservative SEARIE payload from a persisted compatibility result.

    Unknown Dilaanu fields are omitted.  A zero is retained because it is a
    meaningful score in SEARIE (especially for WAITY).
    """
    source = compatibility_score.api_response
    if not isinstance(source, dict):
        raise ValidationError("This compatibility result does not contain Dilaanu score data.")

    person_a = _person_payload(compatibility_score.user)
    person_b = _person_payload(compatibility_score.get_match_target())
    birth_time_known = source.get("birth_time_known") or {}
    person_a["birth_time_known"] = birth_time_known.get("user", person_a["birth_time_known"])
    person_b["birth_time_known"] = birth_time_known.get("match", person_b["birth_time_known"])
    # SEARIE's HS&W convention needs the woman first when the pair is male/female.
    if person_b["sex"] == "F" and person_a["sex"] == "M":
        person_a, person_b = person_b, person_a

    scores = source.get("scores")
    if isinstance(scores, dict):
        chart_type = source["chart_type"]
    else:
        chart_type = "T" if person_a["birth_time_known"] and person_b["birth_time_known"] else "NT"
        scores = _legacy_scores(source, chart_type)
    if scores.get("total_relationship") is None:
        raise ValidationError("This compatibility result is missing total_relationship.")

    payload: dict[str, Any] = {
        "chart_type": chart_type,
        "person_a": person_a,
        "person_b": person_b,
        "relationship_context": relationship_context,
        "scores": scores,
    }
    if relationship_notes.strip():
        payload["relationship_notes"] = relationship_notes.strip()
    for key in ("dealmakers", "dealbreakers", "dealmaker_total", "dealbreaker_total"):
        _copy_if_present(source, payload, key)
    return payload
