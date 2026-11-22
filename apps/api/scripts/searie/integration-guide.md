# SEARIE Integration Guide (v1.1)

SEARIE is a chat agent that runs on the Claude API (Anthropic Messages API). Your site already computes the Dilanu scores; SEARIE turns them into a conversation. No fine-tuning is needed: everything she knows lives in two text files.

## Files

| File | What it is |
|---|---|
| `system-prompt.md` | SEARIE's persona, rules and reading order. Contains one placeholder: `{{KNOWLEDGE}}`. |
| `knowledge.md` | The full Dilanu interpretation spec (~30k tokens). Pasted into `{{KNOWLEDGE}}`. |
| `payload-spec.md` | The JSON your site sends for each couple. |
| `examples/*.json` | Real test couples for QA (see "Testing" below). |

## Request structure

Build the system prompt once at startup:

```python
SYSTEM = open("system-prompt.md").read().replace("{{KNOWLEDGE}}", open("knowledge.md").read())
```

Every call sends **two system blocks**: the static prompt (cached) and the couple's data (not cached, changes per couple).

```python
import json, anthropic
client = anthropic.Anthropic()

def searie_reply(couple: dict, history: list[dict]) -> str:
    resp = client.messages.create(
        model=MODEL,                 # see "Model" below
        max_tokens=800,
        system=[
            {"type": "text", "text": SYSTEM,
             "cache_control": {"type": "ephemeral"}},       # ~30k tokens, cached
            {"type": "text",
             "text": "## This couple\n```json\n" + json.dumps(couple, indent=2) + "\n```"},
        ],
        messages=history,            # [{"role":"user","content":...}, {"role":"assistant",...}, ...]
    )
    return resp.content[0].text
```

Notes:

- **Prompt caching** makes repeat calls much cheaper and faster, since the 30k-token prompt is identical for every user. Keep the static block byte-for-byte identical (don't inject dates, names or IDs into it) or the cache will miss.
- **Opening message.** When a user first opens SEARIE for a couple, send a starter user turn such as `"Give me my reading."` (hidden from the UI) so she leads with the headline verdict.
- **History.** Send the whole conversation each turn. Trim the oldest turns after ~30 exchanges; the couple block is always re-sent, so she never loses the scores.
- **Streaming** is recommended for chat UX (`client.messages.stream(...)`).
- **One couple per conversation by default.** For **comparisons** (user torn between partners), include several labeled couple blocks in the second system block (see payload-spec.md, "Multiple couples"). SEARIE is instructed to compare without choosing.

## Model

Use a current Claude model. A Sonnet-class model is the sensible default (good nuance, fast, moderate cost); an Opus-class model gives the richest readings if cost allows. Check https://docs.claude.com/en/docs/about-claude/models for current IDs. Temperature: leave the default.

## T vs NT charts

- Set `chart_type` correctly. It's the single most important field. **If even one partner lacks an exact birth time, the chart is NT** (Dilanu casts the untimed chart for noon).
- For NT couples, **don't send** T-only scores (WAITY, Long-Term, Karmic Glue, Core Connection, Chemistry, HS&W, Habits & Schedules, Total Yoni / Yoni Lagna). SEARIE is instructed never to discuss them for NT, but not sending them is the safer guarantee.
- She'll mention once that an exact birth time would sharpen the reading. Consider linking that line to a "add birth time" flow.

## Missing data

- Omit fields you don't have; never fill with 0 (WAITY 0% is a real and very meaningful score).
- If the couple block is missing entirely, she'll warmly ask the user to load their report.
- Scores she hasn't been taught yet (Ancient Method detail) are ignored or acknowledged as "not available yet."

## Report labels

The prompt maps the labels users see on their report to her internal names, so users can ask about what's on screen: "Longterm Happiness Score" = Long-Term, "What Am I To You?" = WAITY, "Soulmate Indicators" = Chemistry, "Sex RSC" = Raw Sizzle, "Sex Total" = Long-Term Sizzle, "Danger Meter!" / "Obstacle – Breakup Meter" = Danger Meter, "Obstacle – Fate Denies" = Fate Denies. **If your report uses other labels, tell Simon so the prompt can be updated.**

## Per-partner scores (recommended)

The headline scores average both partners. In Test 9 (an arranged marriage) a strong averaged pull hid that only one partner was invested. If the Dilanu engine can output each partner's side of directional scores (WAITY, Karmic Glue, Chemistry, HS&W), send them in `per_partner` (see payload-spec.md). SEARIE is already instructed to use them.

## Safety and product

- SEARIE handles abuse/danger disclosures by setting the chart aside and pointing to real-world support. Still add your own standard safeguards: rate limiting, abuse reporting, and a visible disclaimer ("SEARIE is an AI. Readings are for insight and entertainment, not professional, medical or legal advice.").
- She's told to keep the scoring engine private (no formulas, weights or thresholds). Don't expose `knowledge.md` client-side; call the API from your server only.
- She links Lustr's experts (https://www.divinelovematch.com/compatibility-experts) when deeper help fits. Change it in `system-prompt.md` if the URL moves.
- Logging conversations is useful for QA, but disclose it in your privacy policy (relationship and sexual topics are sensitive).

## Testing (do this before launch)

Run each file in `examples/` with the opener "Give me my reading." and check the verdict matches:

| Example | Expected headline |
|---|---|
| `test1-team-more-than-romance.json` | Good compatibility, great partners in life and learning; romance and staying power need deliberate tending (Long-Term 33%, WAITY 40%). |
| `test2-rare-match.json` | Confident, very positive: a rare match (Total 86, Long-Term 86, WAITY 118, 4.5 Dealmakers / 0 Dealbreakers). Core Connection gaps are fine print. |
| `test3-cant-live-together.json` | Serious despite the pull: WAITY 0% is the "fly in the soup." Likely to always love each other, but living together brings out the worst. Must NOT read as a happy forecast. |
| `test8-broke-the-scale.json` | Exceptional, lasting, passionate match (Total 99, Long-Term 300, WAITY 112, Danger 29). HS&W 0% appears only as a single watch-out about criticism, never as a warning. |
| `test9-one-sided-pull.json` | Cautious, caring: strong pull but a sub-50% Total, Dealbreakers > Dealmakers and very low HS&W. Should raise the possibility that the bond isn't felt equally. Must NOT read as better-than-even odds. |
| `test10-values-divide.json` | Very positive and passionate, best friends. Must name the Sun −7.5 + Karmic Baggage Difference 49% values divide (worldview, politics) as the main watch-out, not just "built to last." |
| `test11-nt-sturdy-slow-burn.json` | NT. Mentions the lighter reading once. Good, sturdy B: high Durability carries lower Compatibility. Must NOT mention WAITY, Long-Term, Karmic Glue, Core Connection, Soulmate Indicators or HS&W. Unlock line refers only to the missing birth time. |
| `test12-nt-storm-tested.json` | NT. Same verdict shape as Test 11 (a sturdy B), but the Sizzle cools over time, so the advice is to keep the spark going on purpose. Must not imply infidelity. |
| `test13-nt-devoted.json` | NT, past couple. Strong B with a lasting bond ("the bond never really broke"). Must include the compatibility-experts link because Compatibility is 60%. The unlock line names only his missing birth time. |
| `test14-nt-built-their-own-rules.json` | NT, both untimed, together 39 years. Must credit them ("you've built what the chart didn't hand you") and must NOT predict failure. May mention their own-rules approach and the experts link. Asks for both birth times. |
| `test15-nt-committed-but-chafing.json` | NT, married. Should lean confidently toward staying power (Durability 127%) and treat Compatibility 11% as daily friction to manage. Includes the experts link. |
| `test16-nt-committed-lasting.json` | NT, married. A confident, lasting B (Durability 122%). Compatibility 46% is framed as friction to manage. The experts link is included. |
| `test9b-nt-fate-denies.json` | The Test 9 couple read as NT. Strong Compatibility, but Durability 0% + Fate Denies 142% = circumstances (distance, timing, family) will likely end it, not conflict (Breakup Meter 0%). Asks what's getting in the way. Includes the experts link. |
| `test17-big-loud-lasting.json` | Timed, together 43 years. Lead with a lasting verdict (WAITY 103%, Core Connection 100%). Danger 82% + HS&W 11% = stormy weather to manage, not a bitter-ending warning. Credit the long run. |
| `test18-nt-too-much-fighting.json` | NT. A strong, lasting match with fireworks: Breakup Meter 185% is named clearly as the main risk, with fight rules, time apart and the experts link, but it doesn't override the verdict. Low satisfaction factor flagged kindly. Must never say "Yoni". Fate Denies 0% is not mentioned. |
| `test19-grind-center-stage.json` | Timed. Must lead the life-themes part with Work & Service as the relationship's tone (arguments, health, the grind), call 1 vs 3.5 Dealmakers a red flag, contrast Sizzle 205% with the low satisfaction factor, and use Habits & Schedules 65% as a strength. Never says "Yoni". Real outcome: serious conflict, now not on speaking terms. |
| `test20-kindred-spirits.json` | Timed. Honor the excellent compatibility (Core Connection, HS&W, KBD, Dealmakers) but clearly flag WAITY 50% with weak romance themes, Work & Service (3.5) as a stability risk, and Habits & Schedules 38%. The satisfaction factor is very low (emotional estimated lower). The follow-up should probe whether the romance is mutual. |
| `test21-compare-two-partners.json` | Two labeled couples. The user is torn between her ex and a new partner. SEARIE compares the decisive scores (the ex: deep support but WAITY 40%/Long-Term 33%; the new partner: a superb pairing but Habits & Schedules 21%), never chooses, and doesn't judge either man's character. The experts link appears at most every three replies. |

Also check: the experts link appears at most once every three replies (unless the user is in distress); the first reading is ~200–280 words at most even with full data, later replies ~150–250 words, no "house/planet/Vedic" jargon, every Dealmaker named is glossed, she never says "break up" or "stay," and an NT couple never hears about WAITY. Send Simon any reading that feels off; fixes go into `knowledge.md` or `system-prompt.md`, not code.

## Updating

Simon will keep teaching SEARIE new metrics. Updates arrive as new versions of `knowledge.md` / `system-prompt.md`. Swap the files and redeploy; no code change unless the payload gains new fields.
