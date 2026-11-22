# SEARIE Payload Spec (v1.1)

Your site sends one JSON object per couple. SEARIE only interprets it. She never calculates scores. **Send numbers exactly as Dilanu produces them** (percent as a number, e.g. `73` not `"73%"`). Omit a field if the score doesn't exist; don't send `0` for "missing" (0 is a real value, especially for WAITY).

## Shape

Values below are illustrative. Real examples are in `examples/`.

```json
{
  "chart_type": "T",
  "person_a": {"name": "Anna", "sex": "F", "birth_time_known": true},
  "person_b": {"name": "Ben",  "sex": "M", "birth_time_known": true},
  "relationship_context": "dating",
  "relationship_length_years": 2,
  "scores": {
    "total_relationship": 73,
    "long_term": 33,
    "waity": 40,
    "waity_houses": [{"house": 9, "score": 5.5}, {"house": 6, "score": 4.0}],
    "ancient_method": null,
    "modern_method": null,
    "core_connection": {
      "total_percent": 51, "total_points": 0.4,
      "parts": {"moon": -4.3, "ascendant": -3.9, "venus": 8, "sun": -2.4}
    },
    "compatibility": null,
    "durability": null,
    "sizzle": {"raw": 72, "extra_juice": 9, "long_term": 58, "best_sex_checkmark": false},
    "karmic_glue": {"percent": 105, "points": 52.3, "grid": {}},
    "chemistry": 61,
    "danger_meter": 54,
    "karmic_baggage_difference": 73,
    "hsw": {"total_points": 21.6, "percent": 100, "ju_total": 21.6, "sa_total": -2.5, "aspects": []}
  },
  "dealmakers":   [{"title": "Relationship Material", "points": 0.5}],
  "dealbreakers": [{"title": "Obstacles", "points": 1.0}],
  "dealmaker_total": 1.5,
  "dealbreaker_total": 1.0
}
```

## Field rules

| Field | Rule |
|---|---|
| `chart_type` | `"T"` (both exact birth times) or `"NT"` (either or both missing; the untimed chart is cast for noon). Required. |
| `person_a` / `person_b` | `name`, `sex` (`M`/`F`), `birth_time_known`. **Line 1 = the female** in a man/woman couple; HS&W direction depends on this order. |
| `relationship_context` | `dating`, `committed`, `married`, `past`, `prospective`. Changes framing (forecast vs credit vs hindsight). |
| `relationship_length_years` | Optional. |
| `relationship_notes` | Optional free text the user supplies (e.g. "arranged marriage", "long distance"). Helps her frame the reading. |
| `per_partner` | **Strongly recommended if the engine can produce it.** The headline scores are averages of both directions and can hide a one-sided bond (Test 9). Send each partner's side, e.g. `{"person_a": {"waity": 120, "karmic_glue": 210, "chemistry": 130}, "person_b": {...}}`, for any score that has a direction. |
| **T-only** scores | `long_term`, `waity`, `waity_houses`, `karmic_glue`, `core_connection`, `chemistry`, `hsw`, `habits_schedules`, `yoni.total`, `yoni.lagna`, `ancient_method`, `modern_method`. Do not send for NT. |
| **NT-only** scores | `compatibility`, `durability`. Do not send for T. |
| Both | `total_relationship`, `sizzle`, `danger_meter` (if available), `obstacles` (`fate_denies`, `breakup_meter`; breakup_meter is the Danger Meter, send it in either place), `karmic_baggage_difference` (if available), dealmakers/dealbreakers. |
| `waity_houses[].house` | Integer 1-12. SEARIE translates to plain life themes; she never says "house" to users. |
| `dealmakers` / `dealbreakers` | Array of `{title, points}`. `title` must be Simon's exact catalog title. Points: `1.0` full, `0.5` half/one-sided. (If you can only send strings, that works too; she'll assume full strength.) |
| `karmic_glue.grid` | Object of the Karmic Glue grid, rows (intensity, deja_vu, lightning, craving, enchantment) by columns (identity, heart, love, ...). Use whatever keys you have; she reads the numbers. |
| `hsw.aspects` | Per-partner Jupiter/Saturn entries (who gives, to what: Lagna/Moon/Venus/Sun, with points). Needed for the "one-sided criticism" read. If absent, she only uses the totals. |
| `habits_schedules` | % (can exceed 100). **Timed charts only.** Never send for NT. |
| `yoni` | `{"moon": 37}` for NT (Yoni Moon only). For T: `{"total": 62, "lagna": 55, "moon": 70}`. Percent. |
| Percentages | May exceed 100. Negative HS&W points are valid. **Sizzle must be sent as % for timed charts too** (the report currently shows timed Sizzle in points. Convert to % before sending). |

## Priority for v1 (Simon's list, Oct 2026)

**Integral, needed at launch:**
- **Timed:** Total Relationship, Long-Term, WAITY %, WAITY house points (all 12), Karmic Glue, Core Connection, Hidden Strengths & Weaknesses, Soulmate Indicators, Habits & Schedules, Sex RSC, Sex Total, the Best Sex of Your Life alert, Dealmaker/Dealbreaker totals.
- **Not Timed:** Total Relationship, Durability, Compatibility, Sex RSC, Sex Total, Yoni Moon, Obstacle – Breakup, Obstacle – Fate Denies.

**Nice to have (Timed):** Yoni Average, Yoni Lagna, Karmic Baggage Difference, Obstacle – Breakup, Obstacle – Fate Denies.

**Later versions:** Dealmaker/Dealbreaker **names**, Core Connection **parts**, the HS&W **per-cornerstone breakdown**, and the Karmic Glue **grid** (v1 sends totals only). SEARIE already has rules for these and uses them as soon as they arrive.

**Yoni Moon on timed charts:** optional. If you send only `yoni.total` and `yoni.lagna`, SEARIE estimates the emotional side herself.

## Not in v1 (send them if you have them; she'll ignore what she hasn't been taught)

Ancient Method / Modern Method sub-detail. SEARIE has not been trained on these yet and will say she doesn't have them.

## Multiple couples in one conversation

When a user wants to compare relationships (e.g. an ex vs. a new partner), send **one block per couple**, each with a `label` ("Ex – Ben", "New – Dev"), all inside the second system block. SEARIE compares them and never picks for the user. This is a strong premium-feature candidate ("compare up to 3 people").

## What goes into the model

Serialize the object as pretty JSON and send it as a **second system block** (see integration-guide.md), prefixed with `## This couple`.
