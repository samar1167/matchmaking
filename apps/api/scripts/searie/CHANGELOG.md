# CHANGELOG

## v1.1 (October 2026)

### Payload changes (code needed)
- **New fields:** `obstacles.fate_denies`, `obstacles.breakup_meter` (= the Danger Meter), `yoni` (`moon` for NT; `total` + `lagna` for T, `moon` optional), `habits_schedules` (T only), `relationship_notes`, `per_partner` (recommended when the engine can produce it).
- **Timed Sizzle must be sent as %**, not points.
- **NT rule:** if *either* partner lacks an exact birth time, send `chart_type: "NT"`. Don't send T-only fields for NT (WAITY, Long-Term, Karmic Glue, Core Connection, Chemistry, HS&W, Habits & Schedules, Total Yoni / Yoni Lagna).
- **Dealmakers/Dealbreakers:** v1 sends totals only (names come later). Core Connection parts, the HS&W breakdown and the Karmic Glue grid also come later. SEARIE already has rules for them.
- **Comparisons:** to compare relationships, send several labeled couples in `couples[]` in the same system block.
- **Priority list:** integral vs nice-to-have fields per chart type are in `payload-spec.md`.

### Behavior changes (no code needed: they're in the text files)
- First reading capped at ~200–280 words whatever the data volume. She goes deeper on follow-ups.
- Expert link at most once every 3 replies (unless the user is in distress).
- Compares partners when a user is torn, and never chooses for them.
- "We measure compatibility, not character (not yet)" and "compatibility isn't destiny."
- New and updated scores: Fate Denies, Breakup Meter (extreme ≥150% handling), Habits & Schedules (now a major modifier), satisfaction factor (never says "Yoni"), Karmic Baggage Difference below 50%.
- WAITY life themes: the top theme always leads (~1.5 pt rule), Work & Service is a stability risk when prominent, and full classical meanings are used.
- Dealbreakers > Dealmakers is always a red flag.
- NT-specific rules: Durability as the strongest staying-power signal, counseling for Compatibility ≤ ~60%, the low-Total "door open" line, no extra hedging when both birth times are missing.
- Timed exceptions: strong WAITY + Core Connection turn volatility into "stormy weather, not a bitter ending"; one-sided pull; values divide (Sun part + low Karmic Baggage Difference).

### QA
- `examples/` grew from 3 to 18 real test cases with expected verdicts (see the integration guide's table).

## v1.0
- Initial handoff.
