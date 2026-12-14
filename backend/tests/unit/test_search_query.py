"""검색 기간: 최근 N일 프리셋은 90일까지, 직접 선택은 고른 기간 그대로(상한 없음, 2026-12-14)."""

from datetime import date

import pytest
from pydantic import ValidationError

from app.search.query import SearchQuery


def test_custom_range_longer_than_three_months_is_allowed():
    q = SearchQuery.model_validate({"from": "2026-06-01", "to": "2026-12-14"})
    assert (q.date_from, q.date_to) == (date(2026, 6, 1), date(2026, 12, 14))


def test_custom_range_has_no_upper_limit():
    q = SearchQuery.model_validate({"from": "2023-01-01", "to": "2026-12-14"})
    assert q.date_from == date(2023, 1, 1)


def test_custom_range_must_not_be_reversed():
    with pytest.raises(ValidationError, match="from이 to보다 늦습니다"):
        SearchQuery.model_validate({"from": "2026-12-14", "to": "2026-12-01"})


def test_recent_days_preset_stays_at_ninety():
    with pytest.raises(ValidationError):
        SearchQuery.model_validate({"days": 91})
