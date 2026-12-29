"""개찰 결과 저장: 한 공고 참가 업체가 많아도 PostgreSQL 인자 상한(32767)에 걸리지 않는다."""

from decimal import Decimal

from sqlalchemy import func, select

from app.awards import participants
from app.db.models import BidParticipant, BidParticipantFetch
from tests.fakes.g2b import opening_item


async def test_store_many_participants_in_one_notice(db):
    # 13칸 × 3,000행 = 39,000 인자 → 한 번에 넣으면 asyncpg가 거부한다 (운영 2026-11-24)
    n = 3000
    items = [opening_item("R26BK00000001", f"{1000000000 + i}", rank=str(i + 1)) for i in range(n)]
    async with db.transaction() as s:
        stored = await participants.store(s, ("R26BK00000001", "000"), items)
    assert stored == n
    async with db.session() as s:
        rows = await s.scalar(select(func.count()).select_from(BidParticipant))
        fetch = await s.scalar(select(BidParticipantFetch.row_count))
    assert rows == n
    assert fetch == n


async def test_store_blanks_only_values_that_do_not_fit(db):
    # G2B가 투찰률을 464200000(%)으로 준 공고 때문에 백필이 한 달 멈췄다 (운영 2026-12-01~29)
    no = "20230124870"
    items = [
        opening_item(no, "2208115770", amount="46420000", rate="464200000", tech="93.5", price="0"),
        opening_item(no, "1000000001", rate="999999.9996", total="NaN", rank="99999999999"),
        opening_item(no, "1000000002", rate="87.745", amount="9" * 25),
    ]
    async with db.transaction() as s:
        assert await participants.store(s, (no, "000"), items) == 3
    async with db.session() as s:
        rows = {r.bizno: r for r in (await s.scalars(select(BidParticipant))).all()}
    bad = rows["2208115770"]
    assert bad.bid_rate is None
    assert (bad.bid_amount, bad.tech_score, bad.price_score) == (46420000, Decimal("93.5"), 0)
    edge = rows["1000000001"]  # 반올림하면 자리수를 넘는 값, 숫자가 아닌 값, int4를 넘는 순위
    assert (edge.bid_rate, edge.total_score, edge.rank) == (None, None, None)
    ok = rows["1000000002"]
    assert ok.bid_rate == Decimal("87.745") and ok.bid_amount is None
