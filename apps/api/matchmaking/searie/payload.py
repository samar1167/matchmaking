"""Convert a stored Dilaanu compatibility result into SEARIE's payload."""

from __future__ import annotations

from typing import Any

from django.core.exceptions import ValidationError


T_ONLY_SCORES = {
    "long_term", "waity", "waity_houses", "karmic_glue", "core_connection",
    "chemistry", "hsw", "habits_schedules", "yoni", "ancient_method", "modern_method",
}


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
    result = {}
    # Dilaanu names these petals; SEARIE deliberately uses a nested object.
    for source_key, target_key in (("sex_rsc", "raw"), ("sex_total", "long_term")):
        if source.get(source_key) is not None:
            result[target_key] = source[source_key]
    return result or None


def build_searie_payload(compatibility_score: Any, *, relationship_context: str,
                         relationship_notes: str = "") -> dict[str, Any]:
    """Build a conservative SEARIE payload from a persisted compatibility result.

    Unknown Dilaanu fields are omitted.  A zero is retained because it is a
    meaningful score in SEARIE (especially for WAITY).
    """
    source = compatibility_score.api_response
    if not isinstance(source, dict):
        raise ValidationError("This compatibility result does not contain Dilaanu score data.")

    first, second = compatibility_score.user, compatibility_score.get_match_target()
    person_a, person_b = _person_payload(first), _person_payload(second)
    # SEARIE's HS&W convention needs the woman first when the pair is male/female.
    if person_b["sex"] == "F" and person_a["sex"] == "M":
        first, second = second, first
        person_a, person_b = person_b, person_a

    chart_type = "T" if person_a["birth_time_known"] and person_b["birth_time_known"] else "NT"
    scores: dict[str, Any] = {}
    _copy_if_present(source, scores, "total_relationship")
    if "total_relationship" not in scores:
        raise ValidationError("This compatibility result is missing total_relationship.")

    if chart_type == "NT":
        for key in ("compatibility", "durability"):
            _copy_if_present(source, scores, key)
    else:
        for key in T_ONLY_SCORES:
            _copy_if_present(source, scores, key)

    sizzle = _sizzle(source)
    if sizzle:
        scores["sizzle"] = sizzle
    for key in ("danger_meter", "karmic_baggage_difference"):
        _copy_if_present(source, scores, key)
    for key in ("obstacles",):
        _copy_if_present(source, scores, key)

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
