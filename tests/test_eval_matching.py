from datetime import date

from app.matching.engine import ELIGIBLE, MAYBE, NOT_ELIGIBLE, rank
from scripts.eval_matching import (
    COLUMNS,
    Persona,
    Snapshot,
    _company,
    candidates,
    evaluate,
    label_problems,
    load_personas,
    pick,
    read_labels,
    report,
    write_labels,
)

TODAY = date(2026, 12, 13)
SME = [
    {"code": "SIZE", "operator": "in", "value_text": size, "strictness": "hard", "confidence": "column"}
    for size in ("micro", "small", "medium")
]
PERSONA = Persona(
    "mikro-it",
    "test",
    _company(
        {"size": "MICRO", "voivodeship": "mazowieckie", "pkd": ["62.01.Z"], "started_on": "2019-05-06"},
        {"themes": ["DIGITALISATION"], "voivodeship": "mazowieckie", "already_started": "NO"},
    ),
)


def offer(offer_id: str, **fields) -> dict:
    return {
        "offer_id": offer_id,
        "title": f"Nabór {offer_id}",
        "status": "open",
        "closes_on": "2027-01-31",
        "support_form": "grant",
        "url": f"https://example.test/{offer_id}",
        **fields,
    }


OFFERS = (
    offer("a", regions=["mazowieckie"], criteria=SME, themes=["DIGITALISATION"]),
    offer("b", regions=["śląskie"], criteria=SME),  # stated by the source: excludes
    offer("c"),  # says nothing about size or region
    offer("d", status="closed", regions=["mazowieckie"], criteria=SME),
)


def verdicts(snapshot: Snapshot) -> dict[str, str]:
    matches = rank(PERSONA.company, snapshot.live_calls(), snapshot.today, snapshot.eur_pln_rate)
    return {match.call.id: match.eligibility for match in matches}


def test_the_offers_give_one_call_of_every_verdict() -> None:
    assert verdicts(Snapshot(TODAY, 4.3, OFFERS)) == {"a": ELIGIBLE, "b": NOT_ELIGIBLE, "c": MAYBE}


def test_candidates_hide_the_verdict_and_a_rerun_only_adds_new_pairs(tmp_path) -> None:
    path = tmp_path / "labels.csv"
    added = candidates(Snapshot(TODAY, 4.3, OFFERS), [PERSONA], path, per_verdict=7, seed="s")
    assert added == {"mikro-it": 3}  # the closed offer is left out
    rows = read_labels(path)
    assert list(rows[0]) == list(COLUMNS)  # nothing about the matcher's verdict or score
    assert [row["offer_id"] for row in rows] == ["a", "b", "c"]

    rows[0]["eligible"], rows[0]["fits"], rows[0]["note"] = "yes", "yes", "regulamin § 3"
    write_labels(path, rows)
    more = OFFERS + (offer("e", regions=["mazowieckie"]),)
    assert candidates(Snapshot(TODAY, 4.3, more), [PERSONA], path, per_verdict=7, seed="s") == {"mikro-it": 1}
    rows = read_labels(path)
    assert [row["offer_id"] for row in rows] == ["a", "b", "c", "e"]
    assert (rows[0]["eligible"], rows[0]["note"]) == ("yes", "regulamin § 3")


def test_below_the_top_ten_every_verdict_is_sampled() -> None:
    offers = [offer(f"ok{i}", regions=["mazowieckie"], criteria=SME) for i in range(14)]
    offers += [offer(f"no{i}", regions=["śląskie"], criteria=SME) for i in range(5)]
    offers += [offer(f"un{i}") for i in range(5)]
    snapshot = Snapshot(TODAY, 4.3, tuple(offers))
    matches = rank(PERSONA.company, snapshot.live_calls(), TODAY, 4.3)
    chosen = pick("mikro-it", matches, per_verdict=2, seed="s")
    assert chosen[:10] == matches[:10]
    below = [match.eligibility for match in chosen[10:]]
    assert below.count(ELIGIBLE) == below.count(MAYBE) == below.count(NOT_ELIGIBLE) == 2
    assert pick("mikro-it", matches, per_verdict=2, seed="s") == chosen  # the same seed, the same sample


def test_false_exclusions_false_maybe_and_precision_at_ten(capsys) -> None:
    snapshot = Snapshot(TODAY, 4.3, OFFERS)
    rows = [
        {"persona": "mikro-it", "offer_id": "a", "eligible": "yes", "fits": "yes"},
        {"persona": "mikro-it", "offer_id": "b", "eligible": "yes", "fits": "no"},  # the source was wrong
        {"persona": "mikro-it", "offer_id": "c", "eligible": "no", "fits": ""},
        {"persona": "mikro-it", "offer_id": "d", "eligible": "no", "fits": ""},
    ]
    result = evaluate(snapshot, [PERSONA], rows)
    assert dict(result.confusion) == {(ELIGIBLE, "yes"): 1, (NOT_ELIGIBLE, "yes"): 1, (MAYBE, "no"): 1}
    assert [match.call.id for _, match in result.false_exclusions] == ["b"]
    assert result.labels_off_snapshot == 1  # d is closed
    (persona,) = result.personas
    assert (persona.offers, persona.relevant_in_top, persona.unlabelled_in_top) == (3, 1, 0)
    assert persona.precision_at_top == 1 / 3
    assert (persona.unknown["any"], persona.unknown["SIZE"], persona.unknown["REGION"]) == (1, 1, 1)

    report(result, snapshot)
    printed = capsys.readouterr().out
    assert "False exclusions" in printed and "REGION" in printed


def test_labels_other_than_yes_no_or_question_mark_are_refused() -> None:
    rows = [
        {"persona": "mikro-it", "offer_id": "a", "eligible": "tak", "fits": ""},
        {"persona": "nobody", "offer_id": "a", "eligible": "?", "fits": "maybe"},
    ]
    assert len(label_problems(rows, [PERSONA])) == 3


def test_the_personas_load() -> None:
    personas = load_personas()
    assert len(personas) == 6
    assert len({persona.id for persona in personas}) == 6
    assert all(persona.company.project is not None and persona.company.activity_profiles for persona in personas)
