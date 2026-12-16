"""Measure the matcher on companies described by hand (personas) against calls labelled by hand.

    # 1. Freeze the offers the matcher reads: GET /offers of loader-api, as the app asks for them
    python -m scripts.eval_matching snapshot http://localhost:8000 tests/eval/offers_snapshot.json

    # 2. Calls to label for every persona: its top 10 and a sample of the rest, without the matcher's
    #    verdict. Run it again after a change of the matcher or the data: it adds only the pairs not in
    #    the file yet (pooling) and keeps every label.
    python -m scripts.eval_matching candidates tests/eval/offers_snapshot.json tests/eval/match_labels.csv

    # 3. Fill `eligible` (yes, no, or ? when even the call's documents do not settle it) and `fits` (yes or
    #    no: the call pays for what the persona's project needs), then score
    python -m scripts.eval_matching score tests/eval/offers_snapshot.json tests/eval/match_labels.csv

Closed offers are left out: the matcher excludes them by date, which says nothing about its accuracy.
The report gives, per persona and in total:
- the verdicts, and how often a key rule (SIZE, REGION) is UNKNOWN, which needs no labels: the
  uncertainty the accuracy plan attacks;
- the confusion matrix of verdict against label: NOT_ELIGIBLE for a call the company may apply for is a
  false exclusion (target 0), MAYBE for one it may not is a false "Może";
- precision@10: the share of the top 10 that the company may apply for and that fits its project, and
  how many of the top 10 have no label yet.
"""

import argparse
import csv
import hashlib
import json
import sys
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx

from app.calls.loader_repository import CRITERIA_CODES, call_from_offer
from app.companies.activity import profiles_for_pkd
from app.core.config import settings
from app.matching.engine import ELIGIBLE, KEY_RULES, MAYBE, NOT_ELIGIBLE, MatchResult, rank
from app.matching.facts import CallFacts, CompanyFacts, ProjectFacts
from app.matching.rules import HARD, Outcome

PERSONAS = Path(__file__).resolve().parents[1] / "tests" / "eval" / "personas.json"
VERDICTS = (ELIGIBLE, MAYBE, NOT_ELIGIBLE)
COLUMNS = ("persona", "offer_id", "title", "institution", "url", "closes_on", "eligible", "fits", "note")
YES, NO, UNSETTLED = "yes", "no", "?"
TOP = 10
# Excel with Polish regional settings opens a semicolon-separated file as columns
DELIMITER = ";"
_COMPANY_KEYS = {"size", "voivodeship", "pkd", "activity_profiles", "started_on", "has_linked_enterprises", "seat_teryt"}


@dataclass(frozen=True)
class Persona:
    id: str
    description: str
    company: CompanyFacts


@dataclass(frozen=True)
class Snapshot:
    today: date
    eur_pln_rate: float
    offers: tuple[dict[str, Any], ...]

    def live_calls(self) -> list[CallFacts]:
        return [call_from_offer(offer) for offer in self.offers if offer.get("status") != "closed"]


def _company(company: dict[str, Any], project: dict[str, Any] | None) -> CompanyFacts:
    unknown = set(company) - _COMPANY_KEYS
    if unknown:
        raise ValueError(f"unknown company fields: {sorted(unknown)}")
    pkd = tuple(company.get("pkd", ()))
    started = company.get("started_on")
    return CompanyFacts(
        size=company["size"],
        voivodeship=company["voivodeship"],
        pkd=pkd,
        # As in the app: the lines of business the company chose, else those its PKD suggests
        activity_profiles=tuple(company.get("activity_profiles") or profiles_for_pkd(pkd)),
        started_on=date.fromisoformat(started) if started else None,
        has_linked_enterprises=company.get("has_linked_enterprises", False),
        seat_teryt=company.get("seat_teryt"),
        project=None
        if project is None
        else ProjectFacts(**{key: tuple(value) if isinstance(value, list) else value for key, value in project.items()}),
    )


def load_personas(path: Path = PERSONAS) -> list[Persona]:
    rows = json.loads(Path(path).read_text(encoding="utf-8"))
    return [Persona(row["id"], row["description"], _company(row["company"], row.get("project"))) for row in rows]


def take_snapshot(base_url: str, path: Path) -> None:
    if path.exists():
        raise SystemExit(f"{path} exists: a snapshot is never overwritten, its labels refer to it")
    response = httpx.get(f"{base_url.rstrip('/')}/offers", params={"criteria": list(CRITERIA_CODES)}, timeout=60)
    response.raise_for_status()
    offers = response.json()
    data = {
        "taken_at": datetime.now(UTC).isoformat(timespec="seconds"),
        # The day the rules compare deadlines with, so a later score gives the same verdicts
        "today": date.today().isoformat(),
        "eur_pln_rate": settings.eur_pln_rate,
        "offers": offers,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as out:
        json.dump(data, out, ensure_ascii=False, indent=1)
    print(f"{len(offers)} offers in {path}", file=sys.stderr)


def load_snapshot(path: Path) -> Snapshot:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return Snapshot(date.fromisoformat(data["today"]), float(data["eur_pln_rate"]), tuple(data["offers"]))


def ranking(persona: Persona, calls: list[CallFacts], snapshot: Snapshot) -> list[MatchResult]:
    return rank(persona.company, calls, snapshot.today, snapshot.eur_pln_rate)


def _order(*parts: str) -> str:
    return hashlib.md5("|".join(parts).encode()).hexdigest()


def pick(persona_id: str, matches: list[MatchResult], per_verdict: int, seed: str) -> list[MatchResult]:
    """The top of the ranking and, from the rest, a few calls of every verdict (a stratified sample)."""
    chosen = list(matches[:TOP])
    for verdict in VERDICTS:
        rest = [match for match in matches[TOP:] if match.eligibility == verdict]
        rest.sort(key=lambda match: _order(seed, persona_id, match.call.id))
        chosen.extend(rest[:per_verdict])
    return chosen


def read_labels(path: Path) -> list[dict[str, str]]:
    # utf-8-sig: Excel saves the file with a byte order mark
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter=DELIMITER)
        missing = set(COLUMNS) - set(reader.fieldnames or ())
        if missing:
            raise SystemExit(f"{path} has no columns {sorted(missing)}")
        return [{key: (row.get(key) or "").strip() for key in COLUMNS} for row in reader]


def write_labels(path: Path, rows: Iterable[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    with temporary.open("w", encoding="utf-8-sig", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=COLUMNS, delimiter=DELIMITER)
        writer.writeheader()
        writer.writerows(rows)
    temporary.replace(path)  # all or nothing: labels are never left half written


def _row(persona_id: str, call: CallFacts) -> dict[str, str]:
    return {
        "persona": persona_id,
        "offer_id": call.id,
        "title": call.title,
        "institution": call.institution,
        "url": call.url,
        "closes_on": call.closes_at.isoformat() if call.closes_at else "",
        "eligible": "",
        "fits": "",
        "note": "",
    }


def candidates(snapshot: Snapshot, personas: list[Persona], path: Path, per_verdict: int, seed: str) -> Counter:
    """Add the pairs to label to the file, keeping every row already there; returns how many per persona."""
    rows = read_labels(path) if path.exists() else []
    have = {(row["persona"], row["offer_id"]) for row in rows}
    calls = snapshot.live_calls()
    added: Counter = Counter()
    for persona in personas:
        for match in pick(persona.id, ranking(persona, calls, snapshot), per_verdict, seed):
            if (persona.id, match.call.id) not in have:
                rows.append(_row(persona.id, match.call))
                have.add((persona.id, match.call.id))
                added[persona.id] += 1
    # One call for all personas in a row: its rules are read once and labelled for each of them
    rows.sort(key=lambda row: (row["title"].casefold(), row["offer_id"], row["persona"]))
    write_labels(path, rows)
    return added


def label_problems(rows: list[dict[str, str]], personas: list[Persona]) -> list[str]:
    known = {persona.id for persona in personas}
    found = []
    for row in rows:
        where = f"{row['persona']} {row['offer_id']}"
        if row["persona"] not in known:
            found.append(f"{where}: unknown persona")
        if row["eligible"] not in ("", YES, NO, UNSETTLED):
            found.append(f"{where}: eligible {row['eligible']!r} is not yes, no or ?")
        if row["fits"] not in ("", YES, NO):
            found.append(f"{where}: fits {row['fits']!r} is not yes or no")
    return found


def _key_unknown(match: MatchResult) -> set[str]:
    return {r.code for r in match.reasons if r.code in KEY_RULES and r.outcome == Outcome.UNKNOWN}


def _excluding(match: MatchResult) -> str:
    return "; ".join(
        f"{r.code}: {r.message}" for r in match.reasons if r.outcome == Outcome.FAIL and r.strictness == HARD
    )


@dataclass
class PersonaResult:
    persona: str
    offers: int
    verdicts: Counter
    # Offers where a key rule is UNKNOWN, per rule code and 'any' (at least one of them)
    unknown: Counter
    relevant_in_top: int
    unlabelled_in_top: int

    @property
    def precision_at_top(self) -> float | None:
        """Unlabelled calls count as not relevant, so this is a lower bound; None while none is labelled."""
        shown = min(TOP, self.offers)
        return self.relevant_in_top / shown if shown and self.unlabelled_in_top < shown else None


@dataclass
class Evaluation:
    """Everything the report prints, kept apart from the printing so that tests can check the numbers."""

    personas: list[PersonaResult]
    confusion: Counter  # (verdict, label) -> labelled pairs
    false_exclusions: list[tuple[str, MatchResult]]
    false_eligible: list[tuple[str, MatchResult]]
    unlabelled_pairs: int
    labels_off_snapshot: int


def evaluate(snapshot: Snapshot, personas: list[Persona], rows: list[dict[str, str]]) -> Evaluation:
    labels = {(row["persona"], row["offer_id"]): row for row in rows}
    calls = snapshot.live_calls()
    live = {call.id for call in calls}
    result = Evaluation([], Counter(), [], [], 0, sum(1 for _, offer_id in labels if offer_id not in live))
    for persona in personas:
        matches = ranking(persona, calls, snapshot)
        unknown = Counter(code for match in matches for code in _key_unknown(match))
        unknown["any"] = sum(1 for match in matches if _key_unknown(match))
        for match in matches:
            row = labels.get((persona.id, match.call.id))
            if row is None:
                continue
            if row["eligible"] in (YES, NO):
                result.confusion[(match.eligibility, row["eligible"])] += 1
            elif not row["eligible"]:
                result.unlabelled_pairs += 1
            if match.eligibility == NOT_ELIGIBLE and row["eligible"] == YES:
                result.false_exclusions.append((persona.id, match))
            if match.eligibility == ELIGIBLE and row["eligible"] == NO:
                result.false_eligible.append((persona.id, match))
        top = [labels.get((persona.id, match.call.id)) for match in matches[:TOP]]
        result.personas.append(
            PersonaResult(
                persona=persona.id,
                offers=len(matches),
                verdicts=Counter(match.eligibility for match in matches),
                unknown=unknown,
                relevant_in_top=sum(1 for row in top if row and row["eligible"] == YES and row["fits"] == YES),
                unlabelled_in_top=sum(1 for row in top if not (row and row["eligible"])),
            )
        )
    return result


def _pct(part: int, whole: int) -> str:
    return f"{100 * part / whole:.0f}%" if whole else "-"


def _line(name: str, result: PersonaResult, precision: float | None) -> str:
    shown = "-" if precision is None else f"{precision:.2f}"
    return (
        f"{name:<28}{result.verdicts[ELIGIBLE]:>9}{result.verdicts[MAYBE]:>7}{result.verdicts[NOT_ELIGIBLE]:>6}"
        f"{_pct(result.unknown['any'], result.offers):>7}{_pct(result.unknown['SIZE'], result.offers):>8}"
        f"{_pct(result.unknown['REGION'], result.offers):>9}{shown:>7}{result.unlabelled_in_top:>7}"
    )


def report(evaluation: Evaluation, snapshot: Snapshot) -> None:
    offers = len(snapshot.live_calls())
    print(f"Snapshot of {snapshot.today}: {offers} live offers (closed ones left out), EUR/PLN {snapshot.eur_pln_rate}")
    print(f"\n{'persona':<28}{'ELIGIBLE':>9}{'MAYBE':>7}{'NOT':>6}{'key ?':>7}{'SIZE ?':>8}{'REGION ?':>9}"
          f"{'p@10':>7}{'unlab.':>7}")
    total = PersonaResult("all", 0, Counter(), Counter(), 0, 0)
    for result in evaluation.personas:
        print(_line(result.persona, result, result.precision_at_top))
        total.offers += result.offers
        total.verdicts.update(result.verdicts)
        total.unknown.update(result.unknown)
        total.relevant_in_top += result.relevant_in_top
        total.unlabelled_in_top += result.unlabelled_in_top
    if len(evaluation.personas) > 1:
        # The top lists of all personas pooled
        shown = sum(min(TOP, result.offers) for result in evaluation.personas)
        labelled = shown and total.unlabelled_in_top < shown
        print(_line("all", total, total.relevant_in_top / shown if labelled else None))

    labelled = sum(evaluation.confusion.values())
    print(f"\nVerdict against label: {labelled} labelled pairs, {evaluation.unlabelled_pairs} not labelled yet")
    if evaluation.labels_off_snapshot:
        print(f"({evaluation.labels_off_snapshot} labels are for offers not live in this snapshot)")
    print(f"{'':<14}{'may apply':>10}{'may not':>9}")
    notes = {
        ELIGIBLE: 'may not: false "Kwalifikujesz się"',
        MAYBE: 'may not: false "Może"',
        NOT_ELIGIBLE: "may apply: false exclusion (target 0)",
    }
    for verdict in VERDICTS:
        counts = f"{evaluation.confusion[(verdict, YES)]:>10}{evaluation.confusion[(verdict, NO)]:>9}"
        print(f"{verdict:<14}{counts}   {notes[verdict]}")
    for title, found in (("False exclusions", evaluation.false_exclusions), ("False eligible", evaluation.false_eligible)):
        if found:
            print(f"\n{title}:")
            for persona, match in found:
                print(f"  {persona}: {match.call.title} ({match.call.id}) {_excluding(match)}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    snap = commands.add_parser("snapshot", help="freeze GET /offers of loader-api")
    snap.add_argument("loader_url", help="e.g. http://localhost:8000")
    snap.add_argument("path", type=Path)
    pool = commands.add_parser("candidates", help="add the calls to label for every persona")
    pool.add_argument("snapshot", type=Path)
    pool.add_argument("labels", type=Path)
    pool.add_argument("--per-verdict", type=int, default=7, help="calls of each verdict sampled below the top 10")
    pool.add_argument("--seed", default="match-v1")
    scoring = commands.add_parser("score", help="score the matcher against the labels")
    scoring.add_argument("snapshot", type=Path)
    scoring.add_argument("labels", type=Path)
    for command in (pool, scoring):
        command.add_argument("--personas", type=Path, default=PERSONAS)
    args = parser.parse_args()
    # Titles and reasons are Polish; a Windows console would otherwise print them in its legacy code page
    sys.stdout.reconfigure(encoding="utf-8")

    if args.command == "snapshot":
        take_snapshot(args.loader_url, args.path)
        return
    snapshot, personas = load_snapshot(args.snapshot), load_personas(args.personas)
    if args.command == "candidates":
        added = candidates(snapshot, personas, args.labels, args.per_verdict, args.seed)
        print(f"{sum(added.values())} pairs added to {args.labels}: "
              + ", ".join(f"{persona} {count}" for persona, count in added.items()), file=sys.stderr)
        return
    rows = read_labels(args.labels)
    problems = label_problems(rows, personas)
    if problems:
        raise SystemExit(f"{len(problems)} problems in {args.labels}:\n" + "\n".join(problems))
    report(evaluate(snapshot, personas, rows), snapshot)


if __name__ == "__main__":
    main()
