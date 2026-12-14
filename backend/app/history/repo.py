"""내 기록 리포지토리 (SPEC §6.1 개인 자원 접근). 모든 쿼리에 user_id 조건을 강제하고,
남의 자원은 403이 아니라 404로 답한다. 공유 analyses 행은 지우지 않는다 (§6.2).
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from sqlalchemy import ColumnElement, and_, delete, func, not_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    Analysis,
    Bid,
    Bookmark,
    Conversation,
    Message,
    Profile,
    SearchRun,
    SearchRunItem,
    User,
    UserAnalysis,
)
from app.errors import ApiError


def not_found(what: str = "자원") -> ApiError:
    return ApiError(404, "not_found", f"{what}을(를) 찾을 수 없어요.")


# ---------- 검색 기록 ----------


def is_browse(query: dict[str, object]) -> bool:
    """키워드·공고명·기관 없이 연 검색(검색 탭 기본 화면). 기록에 남기지 않는다 (2026-11-23)."""
    return not query.get("keywords") and not query.get("title") and not query.get("org")


def browse_run() -> ColumnElement[bool]:
    """is_browse와 같은 조건을 SQL로: kind='search'이고 조건이 하나도 없는 실행."""
    q = SearchRun.query
    return and_(
        SearchRun.kind == "search",
        func.coalesce(func.jsonb_array_length(q["keywords"]), 0) == 0,
        func.coalesce(q["title"].astext, "") == "",
        func.coalesce(q["org"].astext, "") == "",
    )


async def list_runs(
    s: AsyncSession, user_id: int, kind: str | None, limit: int, offset: int
) -> tuple[list[SearchRun], int]:
    where = [SearchRun.user_id == user_id, not_(browse_run())]
    if kind:
        where.append(SearchRun.kind == kind)
    total = await s.scalar(select(func.count()).select_from(SearchRun).where(*where)) or 0
    rows = (
        await s.execute(
            select(SearchRun)
            .where(*where)
            .order_by(SearchRun.created_at.desc(), SearchRun.id.desc())
            .limit(limit)
            .offset(offset)
        )
    ).scalars()
    return list(rows), total


async def get_run(s: AsyncSession, user_id: int, run_id: int) -> SearchRun:
    run = await s.scalar(
        select(SearchRun).where(SearchRun.id == run_id, SearchRun.user_id == user_id)
    )
    if run is None:
        raise not_found("검색 기록")
    return run


async def run_items(
    s: AsyncSession, run_id: int, limit: int, offset: int
) -> list[tuple[Bid, SearchRunItem]]:
    rows = await s.execute(
        select(Bid, SearchRunItem)
        .join(SearchRunItem, SearchRunItem.bid_id == Bid.id)
        .where(SearchRunItem.run_id == run_id)
        .order_by(SearchRunItem.rank)
        .limit(limit)
        .offset(offset)
    )
    return [(b, i) for b, i in rows.all()]


async def delete_run(s: AsyncSession, user_id: int, run_id: int) -> None:
    await get_run(s, user_id, run_id)
    await s.execute(delete(SearchRun).where(SearchRun.id == run_id, SearchRun.user_id == user_id))
    await s.commit()


# ---------- 분석 기록 ----------


async def link_analysis(
    s: AsyncSession, user_id: int, analysis_id: int, profile_id: int | None
) -> None:
    await s.execute(
        insert(UserAnalysis)
        .values(user_id=user_id, analysis_id=analysis_id, profile_id=profile_id)
        .on_conflict_do_nothing(index_elements=["user_id", "analysis_id"])
    )
    await s.commit()


async def list_analyses(
    s: AsyncSession, user_id: int, limit: int, offset: int
) -> tuple[list[tuple[UserAnalysis, Analysis, Bid, str | None]], int]:
    where = UserAnalysis.user_id == user_id
    total = await s.scalar(select(func.count()).select_from(UserAnalysis).where(where)) or 0
    rows = await s.execute(
        select(UserAnalysis, Analysis, Bid, Profile.name)
        .join(Analysis, Analysis.id == UserAnalysis.analysis_id)
        .join(Bid, Bid.id == Analysis.bid_id)
        .outerjoin(Profile, (Profile.id == UserAnalysis.profile_id) & (Profile.user_id == user_id))
        .where(where)
        .order_by(UserAnalysis.created_at.desc(), UserAnalysis.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return [(u, a, b, name) for u, a, b, name in rows.all()], total


async def get_analysis(
    s: AsyncSession, user_id: int, analysis_id: int, team_id: int | None = None
) -> tuple[UserAnalysis, Analysis]:
    """내 분석 기록. team_id를 주면 팀 분석(_team_link)도 읽는다(§13 P6)."""
    mine = UserAnalysis.user_id == user_id
    who = mine | _team_link(team_id) if team_id is not None else mine
    row = (
        await s.execute(
            select(UserAnalysis, Analysis)
            .join(Analysis, Analysis.id == UserAnalysis.analysis_id)
            .where(who, UserAnalysis.analysis_id == analysis_id)
            .order_by(mine.desc(), UserAnalysis.created_at.desc())
            .limit(1)
        )
    ).first()
    if row is None:
        raise not_found("분석 기록")
    return row[0], row[1]


def _team_link(team_id: int) -> ColumnElement[bool]:
    """팀 분석: 팀 프로필로 만든 분석 + 지금 팀원이 만든 분석(개인 프로필 포함).

    개인 프로필 분석도 팀에 자동 공유한다(2026-12-14 사용자 결정). 기준은 현재 팀원이라
    예전 분석도 보이고, 팀을 나가면 그 사람의 개인 프로필 분석은 팀에서 빠진다."""
    team_profile = UserAnalysis.profile_id.in_(select(Profile.id).where(Profile.team_id == team_id))
    member = UserAnalysis.user_id.in_(select(User.id).where(User.team_id == team_id))
    return team_profile | member


async def list_team_analyses(
    s: AsyncSession, team_id: int, limit: int, offset: int
) -> tuple[list[tuple[UserAnalysis, Analysis, Bid, str | None]], int]:
    """팀 분석(_team_link). 여러 팀원이 같은 분석을 열었어도 한 번만(가장 최근)."""
    latest = (
        select(UserAnalysis.analysis_id, func.max(UserAnalysis.id).label("ua_id"))
        .where(_team_link(team_id))
        .group_by(UserAnalysis.analysis_id)
        .subquery()
    )
    total = await s.scalar(select(func.count()).select_from(latest)) or 0
    rows = await s.execute(
        select(UserAnalysis, Analysis, Bid, Profile.name)
        .join(latest, latest.c.ua_id == UserAnalysis.id)
        .join(Analysis, Analysis.id == UserAnalysis.analysis_id)
        .join(Bid, Bid.id == Analysis.bid_id)
        .outerjoin(Profile, Profile.id == UserAnalysis.profile_id)
        .order_by(UserAnalysis.created_at.desc(), UserAnalysis.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return [(u, a, b, name) for u, a, b, name in rows.all()], total


async def team_latest_analysis_id(s: AsyncSession, team_id: int | None, bid_id: int) -> int | None:
    if team_id is None:
        return None
    return await s.scalar(
        select(UserAnalysis.analysis_id)
        .join(Analysis, Analysis.id == UserAnalysis.analysis_id)
        .where(_team_link(team_id), Analysis.bid_id == bid_id)
        .order_by(UserAnalysis.created_at.desc(), UserAnalysis.id.desc())
        .limit(1)
    )


async def my_latest_analysis_id(s: AsyncSession, user_id: int, bid_id: int) -> int | None:
    return await s.scalar(
        select(UserAnalysis.analysis_id)
        .join(Analysis, Analysis.id == UserAnalysis.analysis_id)
        .where(UserAnalysis.user_id == user_id, Analysis.bid_id == bid_id)
        .order_by(UserAnalysis.created_at.desc(), UserAnalysis.id.desc())
        .limit(1)
    )


async def delete_analysis(s: AsyncSession, user_id: int, analysis_id: int) -> None:
    await get_analysis(s, user_id, analysis_id)
    await s.execute(
        delete(UserAnalysis).where(
            UserAnalysis.user_id == user_id, UserAnalysis.analysis_id == analysis_id
        )
    )
    await s.commit()


# ---------- 북마크 ----------


async def list_bookmarks(s: AsyncSession, user_id: int) -> list[tuple[Bookmark, Bid]]:
    rows = await s.execute(
        select(Bookmark, Bid)
        .join(Bid, Bid.id == Bookmark.bid_id)
        .where(Bookmark.user_id == user_id)
        .order_by(Bookmark.created_at.desc(), Bookmark.id.desc())
    )
    return [(bm, b) for bm, b in rows.all()]


async def put_bookmark(
    s: AsyncSession,
    user_id: int,
    bid_id: int,
    note: str,
    analysis_id: int | None,
    now: datetime,
) -> None:
    if await s.get(Bid, bid_id) is None:
        raise not_found("공고")
    if analysis_id is not None:
        await get_analysis(s, user_id, analysis_id)  # 내 분석만 연결할 수 있다
    stmt = insert(Bookmark).values(
        user_id=user_id, bid_id=bid_id, note=note, analysis_id=analysis_id, created_at=now
    )
    await s.execute(
        stmt.on_conflict_do_update(
            index_elements=["user_id", "bid_id"],
            set_={"note": stmt.excluded.note, "analysis_id": stmt.excluded.analysis_id},
        )
    )
    await s.commit()


async def bookmark_notify(s: AsyncSession, user_id: int, bid_id: int) -> bool:
    """내 북마크의 결과 메일 켜짐 여부(다시 PUT해도 끈 설정은 그대로)."""
    on = await s.scalar(
        select(Bookmark.notify_result).where(Bookmark.user_id == user_id, Bookmark.bid_id == bid_id)
    )
    return bool(on)


async def set_notify(s: AsyncSession, user_id: int, bid_id: int, on: bool) -> Bookmark:
    """내 북마크의 결과 메일 켜기·끄기. 내 북마크가 아니면 404."""
    bm = (
        await s.execute(
            select(Bookmark).where(Bookmark.user_id == user_id, Bookmark.bid_id == bid_id)
        )
    ).scalar_one_or_none()
    if bm is None:
        raise not_found("북마크")
    bm.notify_result = on
    return bm


async def delete_bookmark(s: AsyncSession, user_id: int, bid_id: int) -> None:
    res = await s.execute(
        delete(Bookmark).where(Bookmark.user_id == user_id, Bookmark.bid_id == bid_id)
    )
    if not res.rowcount:  # type: ignore[attr-defined]
        raise not_found("북마크")
    await s.commit()


# ---------- 피드백 대상 ----------


async def owns_target(
    s: AsyncSession,
    user_id: int,
    target_type: Literal["analysis", "assistant_message", "search_run"],
    target_id: int,
) -> bool:
    if target_type == "analysis":
        stmt = select(UserAnalysis.id).where(
            UserAnalysis.user_id == user_id, UserAnalysis.analysis_id == target_id
        )
    elif target_type == "search_run":
        stmt = select(SearchRun.id).where(SearchRun.user_id == user_id, SearchRun.id == target_id)
    else:
        stmt = (
            select(Message.id)
            .join(Conversation, Conversation.id == Message.conversation_id)
            .where(
                Conversation.user_id == user_id,
                Message.id == target_id,
                Message.role == "assistant",
            )
        )
    return await s.scalar(stmt) is not None
