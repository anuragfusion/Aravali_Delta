"""The verdict test (owner, 2026-12-14): appetite rows scored against facts printed in the guides.

A truth fact (ops/verdict_truth.py, kept by two reviewer models) says: on this page, this class, under
this printed line, shows this printed wording. A rows file (ops/verdict_rows.py for written rows; a
branch's own exporter for rows it verified) is scored fact by fact:

  correct           a row for the class on that page and line carries the same wording, or one judged
                    to mean the same
  wrong             such a row carries a wording judged a DIFFERENT appetite (the dangerous outcome)
  differs           another wording nobody has judged yet: reported, never counted as right or wrong
  no_appetite_word  the row's wording was judged not an appetite word (a line name, a contact line):
                    the row lost what the guide says about the class
  unknown           rows are there but carry no wording (a mark not read)
  needs_line        the fact names no line, and the class's rows differ by line: it cannot be judged
  line_unmatched    rows for the class are there, none on the fact's line (counted apart, not wrong)
  missing           no row for the class on that page (a coverage gap)

Wording is compared AS PRINTED: a level is the meaning a person confirmed for a wording (ADR 0050,
0054), so this test never maps a wording to a level itself. Extra words match ("Refer" = "Refer to
underwriting"); a negation never does. Any other pair of wordings is judged ONCE, in a pairs file
(`--pairs`, one JSON line per pair: truth, row, judged = same | different | not_appetite, by), and the
pairs still undecided are written to `pairs_todo.jsonl` for a person. The sealed split is reported as
totals only.

    uv run python -m ops.verdict_eval --truth ops/eval_verdicts_development.jsonl [--truth ...] \
        --rows rules=rules.jsonl [--rows NAME=FILE ...] [--pairs PAIRS.jsonl] --out DIR
"""

import argparse
import html
import json
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from core.enrichment.wording import LOB_NAMES, LOBS, column_key

OUTCOMES = ("correct", "wrong", "differs", "no_appetite_word", "unknown", "needs_line",
            "line_unmatched", "missing")  # fmt: skip
JUDGED = {"same": "correct", "different": "wrong", "not_appetite": "no_appetite_word"}
Pairs = Mapping[tuple[str, str], str]  # pair_key -> same | different | not_appetite
_ALNUM = re.compile(r"[0-9a-z]+")
NEGATIONS = frozenset({"not", "no", "non", "never", "none", "without", "except", "ineligible",
                       "unacceptable", "prohibited", "excluded", "exclude", "decline", "declined",
                       "unavailable", "unable"})  # fmt: skip
MIN_WRAPPED = 2  # a label shorter than this many words never matches a longer one


@dataclass(frozen=True)
class Fact:
    id: str
    carrier: str
    file: str
    page: int
    split: str
    class_label: str
    group: str | None
    line: str | None
    wording: str
    shown_by: str
    states: str | None
    guide: str = ""  # silent (no rule rows when the truth was drafted) | rules


@dataclass(frozen=True)
class Row:
    file: str
    page: int
    class_label: str
    printed_label: str | None
    line: str | None  # the line as printed, when the branch keeps it
    lob_code: str | None
    wording: str | None  # the printed wording the row was read from
    level: str
    group: str | None


def tokens(text: str) -> list[str]:
    return _ALNUM.findall(html.unescape(text).lower())


def same_wording(truth: str, got: str) -> bool:
    a, b = set(tokens(truth)), set(tokens(got))
    if not a or not b:
        return False
    if a == b:
        return True
    short, long_ = (a, b) if len(a) <= len(b) else (b, a)
    return short <= long_ and not (long_ - short) & NEGATIONS


def class_matches(a: str, b: str) -> bool:
    """As printed (case, spacing and punctuation ignored), or one label the first words of the other
    (a label wrapped over lines); never one word against a longer label."""
    x, y = tokens(a), tokens(b)
    if not x or not y:
        return False
    if x == y:
        return True
    short, long_ = (x, y) if len(x) <= len(y) else (y, x)
    return len(short) >= MIN_WRAPPED and long_[: len(short)] == short


def line_codes(printed: str) -> set[str]:
    """The line codes a printed line names: the chunker's own column table, a line's name, or a code."""
    out = set(LOBS.get(column_key(printed), ()))
    out |= {code for code, name in LOB_NAMES.items() if tokens(name) == tokens(printed)}
    if printed.strip().upper() in LOB_NAMES:
        out.add(printed.strip().upper())
    return out


def line_matches(fact_line: str | None, row: Row) -> bool:
    if fact_line is None:
        return True
    if row.line is not None and (
        tokens(row.line) == tokens(fact_line) or line_codes(row.line) & line_codes(fact_line)
    ):
        return True
    return row.lob_code is not None and row.lob_code in line_codes(fact_line)


def _is_class(fact: Fact, row: Row) -> bool:
    labels = [row.class_label] + ([row.printed_label] if row.printed_label else [])
    return any(class_matches(fact.class_label, label) for label in labels)


def _mine(fact: Fact, rows: Iterable[Row]) -> list[Row]:
    return [r for r in rows if r.file == fact.file and r.page == fact.page and _is_class(fact, r)]


def group_kept(fact: Fact, rows: Iterable[Row]) -> str:
    """kept | lost | n/a: whether the class's rows still carry the printed group or segment it sits
    under (a row's `group` holds whatever text it keeps its context in, such as its evidence)."""
    mine = _mine(fact, rows)
    if not fact.group or not mine:
        return "n/a"
    want = set(tokens(fact.group))
    have = [set(tokens(f"{r.group or ''} {r.printed_label or ''}")) for r in mine]
    return "kept" if any(want <= h for h in have) else "lost"


def pair_key(truth: str, got: str) -> tuple[str, str]:
    return " ".join(tokens(truth)), " ".join(tokens(got))


def _one(truth: str, got: str, pairs: Pairs) -> str:
    if same_wording(truth, got):
        return "correct"
    judged = pairs.get(pair_key(truth, got))
    return JUDGED[judged] if judged in JUDGED else "differs"


def outcome(fact: Fact, rows: Iterable[Row], pairs: Pairs | None = None) -> str:
    mine = _mine(fact, rows)
    if not mine:
        return "missing"
    on_line = [r for r in mine if line_matches(fact.line, r)]
    if not on_line:
        return "line_unmatched"
    worded = [r for r in on_line if r.wording]
    if not worded:
        return "unknown"
    if fact.line is None and len({" ".join(tokens(r.wording or "")) for r in worded}) > 1:
        return "needs_line"  # "one appetite for every line" against rows that differ by line
    got = {_one(fact.wording, r.wording or "", pairs or {}) for r in worded}
    for worst in ("wrong", "differs", "correct"):
        if worst in got:
            return worst
    return "no_appetite_word"


def summarise(scored: Iterable[tuple[str, str, str]]) -> dict[str, dict[str, Any]]:
    """(split, group, outcome) -> per split/group: counts, wrong rate (of answered), coverage."""
    groups: dict[str, Counter[str]] = defaultdict(Counter)
    for split, group, got in scored:
        groups[f"{split}/{group}"][got] += 1
    out: dict[str, dict[str, Any]] = {}
    for key, c in sorted(groups.items()):
        n, answered = sum(c.values()), c["correct"] + c["wrong"]
        out[key] = {"n": n, **{o: c[o] for o in OUTCOMES},
                    "wrong_rate": round(c["wrong"] / answered, 4) if answered else 0.0,
                    "coverage": round(answered / n, 4) if n else 0.0}  # fmt: skip
    return out


def _jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]


def _rows_by_file(rows: Sequence[Row]) -> dict[str, list[Row]]:
    out: dict[str, list[Row]] = defaultdict(list)
    for r in rows:
        out[r.file].append(r)
    return out


def score(facts: Sequence[Fact], rows: Sequence[Row], pairs: Pairs) -> list[dict[str, Any]]:
    by_file = _rows_by_file(rows)
    return [
        asdict(f)
        | {
            "outcome": outcome(f, by_file.get(f.file, []), pairs),
            "group_kept": group_kept(f, by_file.get(f.file, [])),
        }
        for f in facts
    ]


def undecided(facts: Sequence[Fact], rows: Sequence[Row], pairs: Pairs) -> Counter[tuple[str, str]]:
    """(truth wording, row wording) -> facts behind it, for every pair still waiting for a person."""
    by_file, out = _rows_by_file(rows), Counter[tuple[str, str]]()
    for f in facts:
        for r in _mine(f, by_file.get(f.file, [])):
            if (
                line_matches(f.line, r)
                and r.wording
                and _one(f.wording, r.wording, pairs) == "differs"
            ):
                out[(f.wording, r.wording)] += 1
    return out


def _report(name: str, scored: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    split_level = summarise((s["split"], s["guide"] or "all", s["outcome"]) for s in scored)
    carriers = summarise(
        (s["split"], s["carrier"], s["outcome"]) for s in scored if s["split"] != "sealed"
    )  # sealed: totals only
    head = ("n", *OUTCOMES, "wrong_rate", "coverage")
    print(f"\n== rows: {name}")
    print(f"{'split/guide':28}" + "".join(f"{h:>15}" for h in head))
    for key, m in split_level.items():
        print(f"{key:28}" + "".join(f"{m[h]:>15}" for h in head))
    groups = Counter((s["split"], s["group_kept"]) for s in scored if s["group_kept"] != "n/a")
    for split in sorted({k[0] for k in groups}):
        print(f"{split:12} printed group kept by the rows: {groups[(split, 'kept')]} of "
              f"{groups[(split, 'kept')] + groups[(split, 'lost')]} facts with a group")  # fmt: skip
    return {"by_split": split_level, "by_carrier": carriers,
            "group": {f"{a}/{b}": n for (a, b), n in sorted(groups.items())}}  # fmt: skip


def load_pairs(path: Path | None) -> dict[tuple[str, str], str]:
    rows = _jsonl(path) if path is not None and path.exists() else []
    return {pair_key(r["truth"], r["row"]): r["judged"] for r in rows if r.get("judged") in JUDGED}


def run(args: argparse.Namespace) -> int:
    facts = [Fact(**r) for path in args.truth for r in _jsonl(path)]
    pairs = load_pairs(args.pairs)
    args.out.mkdir(parents=True, exist_ok=True)
    summary: dict[str, Any] = {"facts": len(facts), "pairs_judged": len(pairs), "rows": {}}
    todo: Counter[tuple[str, str]] = Counter()
    for spec in args.rows:
        name, _, path = spec.partition("=")
        rows = [Row(**r) for r in _jsonl(Path(path))]
        scored = score(facts, rows, pairs)
        todo += undecided([f for f in facts if f.split != "sealed"], rows, pairs)
        for split in sorted({s["split"] for s in scored}):
            mine = [s for s in scored if s["split"] == split]
            (args.out / f"{name}_{split}_outcomes.jsonl").write_text(
                "".join(json.dumps(s) + "\n" for s in mine)
            )
        summary["rows"][name] = {"rows": len(rows), **_report(name, scored)}
    (args.out / "pairs_todo.jsonl").write_text("".join(
        json.dumps({"truth": a, "row": b, "facts": n, "judged": None}) + "\n"
        for (a, b), n in todo.most_common()
    ))  # fmt: skip
    print(
        f"\n{len(todo)} wording pairs undecided (sealed left out) -> {args.out / 'pairs_todo.jsonl'}"
    )
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2))
    return 0


def parse(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Score appetite rows against printed truth facts.")
    p.add_argument("--truth", type=Path, action="append", required=True)
    p.add_argument("--rows", action="append", required=True, help="NAME=FILE, repeatable")
    p.add_argument("--pairs", type=Path, default=None, help="judged wording pairs (JSON lines)")
    p.add_argument("--out", type=Path, required=True)
    return p.parse_args(argv)


if __name__ == "__main__":
    sys.exit(run(parse(sys.argv[1:])))
