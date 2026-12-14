"""북마크한 사전규격의 본공고 찾기 + 자동 북마크 (5분 타이머, 설계 2026-12-14).

G2B 호출 없음: 본공고는 수집기가 이미 DB에 넣는다.
근거 docs/decisions/2026-12-14-prespec-to-notice-link.md.
1. 번호: 일반공고 prespec_reg_no(본공고의 bfSpecRgstNo, 쉼표 목록일 수 있음)에
   사전규격 번호가 든 것 중 공고일이 가장 이른 것
2. 보조: 번호가 빈 일반공고 중 사업명(same_title)·수요기관(띄어쓰기 무시)이 같고
   사전규격 등록 뒤에 올라온 것
찾으면 prespec_notice_links에 남기고(한 번만), 사전규격을 북마크한 사람마다 본공고 북마크를 만든다
(메모·알림 설정 복사, 이미 있으면 그대로). 메일은 Change(사전규격, "notice")로 대기열이 정한다.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta

from sqlalchemy import DateTime, and_, exists, func, literal, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Bid, Bookmark, PrespecNoticeLink
from app.deps import Deps
from app.results.checker import Change, same_title
from app.results.schedule import NOTICE_DAYS

# 번호 연결 후보는 사전규격 등록 조금 전부터 본다((source, notice_at) 인덱스로 좁힘)
_NUMBER_SLACK = timedelta(days=7)


def _flat(s: str | None) -> str:
    return re.sub(r"\s+", "", s or "")


def _numbers(value: str | None) -> set[str]:
    return {n.strip() for n in (value or "").split(",") if n.strip()}


def _demand_org(pre: Bid) -> str:
    raw = pre.raw or {}
    return _flat(raw.get("rlDminsttNm") or raw.get("orderInsttNm") or pre.org_name)


async def _by_number(s: AsyncSession, pre: Bid) -> Bid | None:
    assert pre.notice_at is not None  # 대상 질의에서 notice_at으로 거른다
    rows = await s.execute(
        select(Bid)
        .where(
            Bid.source == "regular",
            Bid.notice_at >= pre.notice_at - _NUMBER_SLACK,
            Bid.prespec_reg_no.contains(pre.bid_no, autoescape=True),
        )
        .order_by(Bid.notice_at, Bid.id)
    )
    return next((b for b in rows.scalars() if pre.bid_no in _numbers(b.prespec_reg_no)), None)


async def _by_title(s: AsyncSession, pre: Bid) -> Bid | None:
    org = _demand_org(pre)
    if not org or pre.notice_at is None:
        return None
    notice_org = func.coalesce(Bid.raw["dminsttNm"].astext, Bid.org_name)
    rows = await s.execute(
        select(Bid)
        .where(
            Bid.source == "regular",
            Bid.notice_at >= pre.notice_at,
            or_(Bid.prespec_reg_no.is_(None), Bid.prespec_reg_no == ""),
            func.regexp_replace(notice_org, r"\s+", "", "g") == org,
        )
        .order_by(Bid.notice_at, Bid.id)
    )
    return next((b for b in rows.scalars() if same_title(b.title, pre.title)), None)


async def find_notices(deps: Deps, now: datetime) -> list[Change]:
    """북마크된 사전규격 중 본공고가 새로 보인 것. 찾은 그 실행에서 자동 북마크까지 한다."""
    out: list[Change] = []
    async with deps.db.transaction() as s:
        targets = (
            await s.execute(
                select(Bid)
                .where(
                    Bid.source == "prespec",
                    Bid.notice_at >= now - timedelta(days=NOTICE_DAYS),
                    exists().where(Bookmark.bid_id == Bid.id),
                    ~exists().where(PrespecNoticeLink.prespec_bid_id == Bid.id),
                )
                .order_by(Bid.id)
            )
        ).scalars()
        for pre in list(targets):
            by_title = False
            hit = await _by_number(s, pre)
            if hit is None:
                hit, by_title = await _by_title(s, pre), True
            if hit is None:
                continue
            s.add(
                PrespecNoticeLink(
                    prespec_bid_id=pre.id, notice_bid_id=hit.id, found_at=now, by_title=by_title
                )
            )
            await s.execute(
                insert(Bookmark)
                .from_select(
                    ["user_id", "bid_id", "note", "notify_result", "created_at"],
                    select(
                        Bookmark.user_id,
                        literal(hit.id),
                        Bookmark.note,
                        Bookmark.notify_result,
                        literal(now, DateTime(timezone=True)),
                    ).where(and_(Bookmark.bid_id == pre.id, Bookmark.created_at < now)),
                )
                .on_conflict_do_nothing(index_elements=["user_id", "bid_id"])
            )
            out.append(Change(pre.id, "notice"))
    return out
