"""The confirm queue and group confirmation (ADR 0054), for one person confirming many wordings fast.

A group is (kind, wording, carrier): the same printed wording of one kind on the latest documents of one
carrier's sources. The wording is compared after the normalisation the reader's own checks use (case,
spacing, dashes and punctuation ignored); every entry's own printed wording is still shown. A group is
confirmed entry by entry through the definer functions, so each entry gets its own `confirmed_by` and
`confirmed_at`, in the caller's ONE transaction: any refusal rolls the whole group back. Across carriers
only with `--all-carriers`: the person states the wording means the same for every carrier.
"""

import shlex
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from core.chunking.vision import norm
from core.db.repositories.legend import (
    LEVELS,
    touch_confirm_legend_entry,
    touch_confirm_lob_codes,
    touch_confirm_lob_entry,
)
from core.db.repositories.legend_queue import fetch_confirm_queue
from core.db.repositories.reference import fetch_lob_names
from core.hashing.normalise import normalise
from core.models.legend import QueueEntry

_EVIDENCE = 80  # characters of an entry's evidence shown per line


class Refused(Exception):
    """One line for the person; nothing of the group is written."""


def group_key(text: str | None) -> str:
    return norm(normalise(text or ""))


@dataclass(frozen=True)
class Group:
    kind: str
    carrier: str | None  # None on a merged group: see `carriers`
    wording: str  # the first entry's printed wording
    entries: tuple[QueueEntry, ...]
    waiting: int  # summed once per document
    merged: bool = False  # one group over every carrier: confirm with --all-carriers

    @property
    def carriers(self) -> tuple[str, ...]:
        return tuple(sorted({e.carrier or "(none)" for e in self.entries}))

    @property
    def documents(self) -> int:
        return len({e.document_id for e in self.entries})


def groups(entries: Sequence[QueueEntry], merge_carriers: bool = False) -> list[Group]:
    """Pure. Most rows waiting first, then most entries, then by kind and wording.

    `merge_carriers`: the same printed wording is ONE group over every carrier (a view only: the
    person still states it means the same everywhere by confirming with --all-carriers)."""
    by: dict[tuple[str, str, str], list[QueueEntry]] = {}
    for e in entries:
        carrier = "" if merge_carriers else group_key(e.carrier)
        by.setdefault((e.kind, group_key(e.wording), carrier), []).append(e)
    out = [
        Group(es[0].kind, None if merge_carriers else es[0].carrier, es[0].wording, tuple(es),
              sum({e.document_id: e.waiting for e in es}.values()), merge_carriers)
        for es in by.values()
    ]  # fmt: skip
    return sorted(out, key=lambda g: (-g.waiting, -len(g.entries), g.kind, group_key(g.wording)))


def select_group(
    entries: Sequence[QueueEntry], kind: str, wording: str, carrier: str | None
) -> list[QueueEntry]:
    """Pure. `carrier` None: every carrier; "" : sources that name no carrier."""
    return [
        e for e in entries
        if e.kind == kind and group_key(e.wording) == group_key(wording)
        and (carrier is None or group_key(e.carrier) == group_key(carrier))
    ]  # fmt: skip


def suggest_codes(wording: str, lobs: Mapping[str, str]) -> str | None:
    """Pure. The line-of-business code whose code or name IS the printed wording (after `group_key`).

    A hint on the command line, never a confirmation: no alias table, so a wording that is only close
    ('Umbrella' for 'Umbrella / excess') or has no code at all gets none, and a person decides."""
    k = group_key(wording)
    hits = [c for c, name in lobs.items() if k in (group_key(c), group_key(name))]
    return hits[0] if len(hits) == 1 else None


def _command(g: Group, lobs: Mapping[str, str]) -> str:
    value = "CODE [CODE ...]" if g.kind == "lob" else "LEVEL"
    if g.kind == "lob" and (hint := suggest_codes(g.wording, lobs)):
        value = f"{hint}  (suggested: the printed wording is that code or its name)"
    who = "--all-carriers" if g.merged else f"--carrier {shlex.quote(g.carrier or '')}"
    return (f"uv run python -m ops.confirm_legend confirm-group {g.kind} {shlex.quote(g.wording)} "
            f"{value} {who} --reviewer NAME")  # fmt: skip


def render(gs: Sequence[Group], lobs: Mapping[str, str] = {}) -> str:
    """Pure. Plain text for a terminal."""
    lines: list[str] = []
    for i, g in enumerate(gs, 1):
        who = (
            f"carriers {', '.join(g.carriers)}" if g.merged else f"carrier {g.carrier or '(none)'}"
        )
        lines.append(f"[{i}] {g.kind} {g.wording!r}  {who}  "
                     f"{len(g.entries)} entries on {g.documents} documents  rows waiting {g.waiting}")  # fmt: skip
        for e in g.entries:
            ev = e.evidence if len(e.evidence) <= _EVIDENCE else e.evidence[: _EVIDENCE - 3] + "..."
            lines.append(
                f"    {e.url or '-'} p{e.page}  doc {e.document_id}  entry {e.entry_id}  {ev!r}"
            )
        lines.append(f"    {_command(g, lobs)}")
    return "\n".join(lines) if lines else "nothing to confirm"


async def queue(
    session: AsyncSession,
    kind: str | None,
    carrier: str | None,
    per_carrier: bool = False,
    skip_headings: bool = False,
) -> str:
    """The same wording of every carrier is one group unless `per_carrier` or a `carrier` filter is
    given. `skip_headings`: most headings name a class group, not a level, so a person asking only
    for what gives a level leaves them out."""
    found = await fetch_confirm_queue(session, kind)
    if skip_headings:
        found = [e for e in found if e.kind != "heading"]
    if carrier is not None:
        found = [e for e in found if group_key(e.carrier) == group_key(carrier)]
    merge = not per_carrier and carrier is None
    return render(groups(found, merge), await fetch_lob_names(session))


async def _confirm_one(
    s: AsyncSession, e: QueueEntry, values: Sequence[str], reviewer: str, allowed: Sequence[str]
) -> str:
    if e.kind != "lob":
        return await touch_confirm_legend_entry(s, e.entry_id, values[0], reviewer, allowed)
    if len(values) == 1:
        return await touch_confirm_lob_entry(s, e.entry_id, values[0], reviewer, allowed)
    return await touch_confirm_lob_codes(s, e.entry_id, values, reviewer, allowed)


@dataclass(frozen=True)
class GroupRequest:
    kind: str
    wording: str
    values: tuple[str, ...]
    carrier: str | None  # None only with --all-carriers (the parser enforces one of the two)
    reviewer: str


async def confirm_group(
    s: AsyncSession, req: GroupRequest, allowed: Sequence[str]
) -> list[QueueEntry]:
    """Every unconfirmed entry of the group, or Refused. An unknown code raises IntegrityError."""
    if not req.reviewer.strip() or req.reviewer not in allowed:
        raise Refused("not_allowed: reviewer is not in legend_confirmers; nothing was written")
    if req.kind != "lob" and (len(req.values) != 1 or req.values[0] not in LEVELS):
        raise Refused(f"refused: one level, one of {', '.join(LEVELS)}")
    found = select_group(await fetch_confirm_queue(s, req.kind), req.kind, req.wording, req.carrier)
    if not found:
        raise Refused("refused: no unconfirmed entry in that group; nothing was written")
    for e in found:
        out = await _confirm_one(s, e, req.values, req.reviewer, allowed)
        if out != "confirmed":  # e.g. confirmed meanwhile by someone else: the whole group stops
            raise Refused(f"refused: entry {e.entry_id} is {out}; nothing was written")
    return found
