"""The bake-off's pure parts: the dry-run estimate, one call's record, and that a failed or
uncertain call is written as what it is. No model, no network."""

import pytest

from core.chunking.vision_schema import PageReading, ReadList
from core.config.settings import Settings
from core.models.context import CallScope
from ops.bakeoff_pages import PageRef
from ops.bakeoff_run import VARIANTS, estimate, model_settings, read_and_score, record, variants_for
from tests.unit.pdf_builders import text_page

pytestmark = pytest.mark.unit
PAGE = text_page(1, ["Row 1", "Row 2"], ["Column A"], {})
SCOPE = CallScope("GLOBAL", "0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b")


class Fake:
    def __init__(self, reading: PageReading) -> None:
        self.reading, self.calls = reading, []

    async def llm_extract_page(self, system, text, schema, scope, images=()):  # type: ignore[no-untyped-def]
        self.calls.append(text)
        self.images = images
        return self.reading


def test_the_estimate_is_a_range_and_text_plus_image_costs_more_than_image_alone() -> None:
    refs = [PageRef("carrier-A", "a.pdf", "s", 1, 2000, 612.0, 792.0)]
    lo_i, hi_i = estimate(refs, 8, ("image",))
    lo_t, hi_t = estimate(refs, 8, ("text+image",))
    assert 0 < lo_i < hi_i and lo_t > lo_i and hi_t > hi_i


def test_the_estimate_scales_with_the_number_of_models() -> None:
    refs = [PageRef("carrier-A", "a.pdf", "s", 1, 2000, 612.0, 792.0)]
    assert estimate(refs, 8, VARIANTS)[1] == 8 * estimate(refs, 1, VARIANTS)[1]


async def test_the_text_variant_sends_the_page_text_and_the_image_variant_does_not() -> None:
    g = Fake(PageReading(lists=[ReadList(heading="Row 1", items=["Row 2"])]))
    _, score = await read_and_score(g, b"png", PAGE, "text+image", SCOPE)
    await read_and_score(g, b"png", PAGE, "image", SCOPE)
    assert "extracted text" in g.calls[0] and "extracted text" not in g.calls[1]
    assert (score.named, score.verified) == (1, 1)


def test_a_failed_call_is_recorded_as_failed_with_no_counts_never_as_zero() -> None:
    out = record({"model": "m"}, None, None, None, "TimeoutError: slow")
    assert out["ok"] is False and "named" not in out and out["error"].startswith("TimeoutError")


async def test_a_record_keeps_what_the_model_named_what_verified_and_what_it_doubted() -> None:
    g = Fake(
        PageReading(
            lists=[ReadList(heading="Row 1", items=["Row 2", "Row 99"])], uncertain=["blur"]
        )
    )
    reading, score = await read_and_score(g, b"png", PAGE, "image", SCOPE)
    out = record({"model": "m"}, reading, score, None, None)
    assert (out["named"], out["verified"], out["uncertain"]) == (2, 1, 1)
    assert out["labels"] == ["Row 2", "Row 99"] and out["uncertain_text"] == ["blur"]


async def test_the_text_variant_sends_no_image_at_all() -> None:
    g = Fake(PageReading(lists=[ReadList(heading="Row 1", items=["Row 2"])]))
    _, score = await read_and_score(g, b"png", PAGE, "text", SCOPE)
    assert g.images == () and "extracted text" in g.calls[0] and score.verified == 1


def test_a_text_only_model_runs_the_text_variant_and_never_an_image_one() -> None:
    only = {"bakeoff-text-only"}
    assert variants_for("bakeoff-text-only", ("image", "text+image", "text"), only) == ("text",)
    assert variants_for("bakeoff-sees", ("image", "text+image", "text"), only) == (
        "image",
        "text+image",
    )


def test_a_model_with_a_lower_output_limit_is_capped_and_the_others_keep_the_default() -> None:
    base, caps = Settings(), {"bakeoff-small": 10000}
    assert model_settings(base, "bakeoff-small", caps).vision_max_tokens == 10000
    assert model_settings(base, "bakeoff-other", caps).vision_max_tokens == base.vision_max_tokens


def test_the_config_marks_the_models_that_cannot_see_and_the_one_with_a_lower_limit() -> None:
    from ops.model_bakeoff import model_info

    info = model_info()
    assert sum(bool(i.get("text_only")) for i in info.values()) == 2
    assert [i["max_output_tokens"] for i in info.values() if "max_output_tokens" in i] == [10000]
