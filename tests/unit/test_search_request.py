"""k is a count of chunks: below one there is nothing to return, and a silent one-hit answer to k=0 is wrong."""

import pytest

from core.models.search import SearchRequest


@pytest.mark.parametrize("k", [0, -1])
def test_k_below_one_is_refused(k: int) -> None:
    with pytest.raises(ValueError, match="k"):
        SearchRequest("q", k=k)


def test_k_of_one_is_allowed() -> None:
    assert SearchRequest("q", k=1).k == 1
