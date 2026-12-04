"""The route is decided by code from RESOLVED inputs, never by a model (docs/06, invariant 7 spirit).

Structured needs one carrier and a class the carrier prints. Anything less is a semantic question:
guessing a carrier or a class from free text is how a plausible wrong answer is made.
"""

import dataclasses
from uuid import uuid4

import pytest

from core.models.search import Filters
from core.retrieval.route import StructuredAnswer, StructuredRow, route

CAR = uuid4()


@pytest.mark.parametrize(
    ("carriers", "label", "expected"),
    [
        ((CAR,), "Roofing contractors", "structured"),
        ((CAR,), "  roofing   CONTRACTORS ", "structured"),
        ((), "Roofing contractors", "semantic"),  # no carrier named
        ((CAR, uuid4()), "Roofing contractors", "semantic"),  # two carriers: a comparison
        ((CAR,), "", "semantic"),
        ((CAR,), "   ", "semantic"),
        ((CAR,), None, "semantic"),
    ],
)
def test_route_needs_one_carrier_and_a_class(
    carriers: tuple,
    label: str | None,
    expected: str,  # type: ignore[type-arg]
) -> None:
    assert route(Filters(carrier_ids=carriers), label) == expected


def _row(**over: object) -> StructuredRow:
    base: dict[str, object] = {
        "class_label": "x", "lob_code": "GL", "appetite": "target", "jurisdiction_code": "US-TX",
        "scope": "global", "authority_type": "carrier_published", "authority_rank": 10,
        "confidence": 1.0, "page_start": 1, "jurisdiction_mode": "explicit_inclusion",
        "scope_resolution": "expanded", "licence_status": "not_evaluated",
        "appointment_status": "not_evaluated", "jurisdiction_exclusions": (), "source_chunk_id": uuid4(), "document_id": uuid4(),
    }  # fmt: skip
    return StructuredRow(**{**base, **over})  # type: ignore[arg-type]


def test_no_rows_is_not_established_and_asks_for_the_semantic_path_too() -> None:
    a = StructuredAnswer(matched=(), unscoped=(), excluded=())
    assert (
        not a.established and a.needs_semantic
    )  # absence is a gap, never a decline (invariant 17)


def test_rows_with_no_state_alone_do_not_establish_a_state_question() -> None:
    a = StructuredAnswer(matched=(), unscoped=(_row(jurisdiction_code=None),), excluded=())
    assert not a.established and a.needs_semantic


def test_every_row_says_licence_and_appointment_were_not_evaluated() -> None:
    """Appetite is not placement (invariant 13): until Phase F, a row must say it never checked
    licence or appointment, so an absent field cannot be read as 'fine'."""
    r = _row()
    assert (r.licence_status, r.appointment_status) == ("not_evaluated", "not_evaluated")


def test_a_row_cannot_be_built_without_saying_both_so_phase_f_cannot_forget() -> None:
    fields = {f.name: f for f in dataclasses.fields(StructuredRow)}
    for name in ("licence_status", "appointment_status"):
        assert name in fields and fields[name].default is dataclasses.MISSING
    with pytest.raises(TypeError):
        StructuredRow(**{k: v for k, v in vars(_row()).items() if k != "licence_status"})  # type: ignore[arg-type]


def test_an_exception_alone_does_not_establish_but_asks_for_the_text() -> None:
    ex = _row(jurisdiction_mode="all_except", jurisdiction_exclusions=("US-TX",))
    a = StructuredAnswer(matched=(), unscoped=(), excluded=(ex,))
    assert not a.established and a.needs_semantic


def test_only_a_known_appetite_establishes() -> None:
    assert not StructuredAnswer((_row(appetite="unknown"),), (), ()).established
    assert StructuredAnswer((_row(appetite="declined"),), (), ()).established


def test_retrieval_can_only_embed() -> None:
    """Invariant 12 and docs/06: no generative model is reachable from retrieval. The gateway it
    is given is typed as an embedder, so mypy refuses a call to anything else."""
    import typing

    from core.retrieval.scope import Embedder, RetrievalDeps

    assert typing.get_type_hints(RetrievalDeps)["gateway"] is Embedder
    public = {n for n in vars(Embedder) if not n.startswith("_")}
    assert public == {"llm_embed"}


def test_a_semantic_hit_also_says_licence_and_appointment_were_not_evaluated() -> None:
    """Invariant 13 covers every result, not only the structured ones."""
    from core.models.search import Hit

    fields = {f.name: f for f in dataclasses.fields(Hit)}
    for name in ("licence_status", "appointment_status"):
        assert name in fields and fields[name].default is dataclasses.MISSING
