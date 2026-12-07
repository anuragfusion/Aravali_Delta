"""Licence, appointment and line of authority are three fields (invariant 13, ADR 0029). A missing
record is `not_recorded`, never `not_held` (invariant 17); only a recorded fact says otherwise."""

from datetime import date

from core.models.resolution import Appointment, Licence
from core.resolution.placement import placement_status

TODAY = date(2026, 12, 7)


def lic(**kw):
    base = {"jurisdiction": "US-TX", "loa_codes": ("GL", "WC"), "surplus_lines": False,
            "effective_from": date(2020, 1, 1), "effective_to": None}  # fmt: skip
    return Licence(**{**base, **kw})


def app(**kw):
    base = {"carrier_id": "carrier-A", "jurisdiction": "US-TX", "appointment_type": "direct",
            "effective_from": date(2020, 1, 1), "effective_to": None}  # fmt: skip
    return Appointment(**{**base, **kw})


def place(licences, appts, *, paper="admitted", lob="GL"):
    return placement_status("US-TX", lob, "carrier-A", paper, licences, appts, TODAY)


def test_all_three_held_has_no_warning():
    p = place([lic()], [app()])
    assert (p.licence, p.appointment, p.loa) == ("held", "held", "held")
    assert p.warnings == ()


def test_no_records_at_all_is_not_recorded_never_not_held():
    p = place([], [])
    assert (p.licence, p.appointment, p.loa) == ("not_recorded",) * 3
    assert set(p.warnings) == {"licence:no_record", "appointment:no_record", "loa:no_record"}


def test_a_perfect_appetite_with_no_appointment_is_a_warning():
    p = place([lic()], [])
    assert p.appointment == "not_recorded"
    assert p.warnings == ("appointment:no_record",)


def test_the_three_fields_are_independent():
    p = place([lic(loa_codes=("WC",))], [app()])
    assert (p.licence, p.appointment, p.loa) == ("held", "held", "not_recorded")
    assert p.warnings == ("loa:vocabulary_missing",)


def test_an_appointment_for_another_carrier_or_state_does_not_count():
    assert place([lic()], [app(carrier_id="carrier-B")]).appointment == "not_recorded"
    assert place([lic()], [app(jurisdiction="US-OK")]).appointment == "not_recorded"
    assert (
        place([lic()], [app(jurisdiction=None)]).appointment == "not_recorded"
    )  # NULL is not "all"


def test_a_licence_for_another_state_does_not_count():
    assert place([lic(jurisdiction="US-OK")], [app()]).licence == "not_recorded"


def test_an_expired_record_is_lapsed_a_known_fact():
    p = place([lic(effective_to=date(2026, 1, 1))], [app(effective_to=date(2025, 6, 30))])
    assert (p.licence, p.appointment) == ("lapsed", "lapsed")
    assert set(p.warnings) == {"licence:lapsed", "appointment:lapsed", "loa:no_record"}


def test_the_window_ends_are_both_valid_days():
    assert place([lic(effective_to=TODAY)], [app(effective_from=TODAY)]).licence == "held"
    assert place([lic()], [app(effective_from=TODAY)]).appointment == "held"


def test_a_record_not_yet_effective_is_not_held():
    p = place([lic()], [app(effective_from=date(2027, 1, 1))])
    assert p.appointment == "not_recorded"


def test_empty_or_null_loa_codes_is_not_recorded_not_not_held():
    assert place([lic(loa_codes=None)], [app()]).loa == "not_recorded"
    assert place([lic(loa_codes=())], [app()]).loa == "not_recorded"


def test_surplus_paper_needs_a_surplus_lines_licence():
    assert place([lic(surplus_lines=False)], [app()], paper="surplus").licence == "not_held"
    assert place([lic(surplus_lines=None)], [app()], paper="surplus").licence == "not_recorded"
    assert place([lic(surplus_lines=True)], [app()], paper="surplus").licence == "held"


def test_unknown_paper_is_not_assumed_admitted_or_surplus():
    p = place([lic(surplus_lines=False)], [app()], paper=None)
    assert p.licence == "held"  # no extra requirement is invented
    assert p.paper == "unknown"


def test_appointment_type_is_carried_for_display():
    assert place([lic()], [app(appointment_type="wholesaler")]).appointment_type == "wholesaler"


def test_a_state_a_does_not_suppress_state_b():
    a = placement_status("US-TX", "GL", "carrier-A", "admitted", [lic()], [app()], TODAY)
    b = placement_status("US-OK", "GL", "carrier-A", "admitted", [lic()], [app()], TODAY)
    assert a.licence == "held"
    assert b.licence == "not_recorded"


def test_a_licence_with_no_start_date_is_valid_from_the_beginning():
    # tenant_jurisdictions.effective_from is nullable: NULL is "no limit", not a crash or "never valid"
    p = place([lic(effective_from=None)], [app(effective_from=None)])
    assert (p.licence, p.appointment) == ("held", "held")


# --- line of authority: no vocabulary exists, so absence can never be "not held" (docs/verify.md) ----


def test_a_line_of_authority_we_cannot_compare_is_not_recorded_and_says_why():
    # loa_codes is free text and the line is an LOB code: they share no vocabulary, so "GL is not in
    # ('PROPERTY AND CASUALTY',)" proves nothing. A false "not held" drops a carrier they could place.
    p = place([lic(loa_codes=("PROPERTY AND CASUALTY",))], [app()])
    assert (p.loa, p.warnings) == ("not_recorded", ("loa:vocabulary_missing",))


def test_loa_is_never_not_held_whatever_the_codes_say():
    for codes in (("WC",), ("A", "B", "C"), ("gl",), ("GENERAL LIABILITY",)):
        assert place([lic(loa_codes=codes)], [app()], lob="GL").loa != "not_held"


def test_an_exact_match_is_held():
    assert place([lic(loa_codes=("GL",))], [app()]).loa == "held"


def test_no_licence_and_no_codes_are_a_different_reason_from_a_vocabulary_gap():
    assert place([], [app()]).warnings == ("licence:no_record", "loa:no_record")
    assert place([lic(loa_codes=())], [app()]).warnings == ("loa:no_record",)
