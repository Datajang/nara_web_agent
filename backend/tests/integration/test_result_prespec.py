"""사전규격 → 본공고 찾기·자동 북마크 (계획 2026-12-14 Task 2). DB만 본다(G2B 호출 없음)."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import insert, select

from app.db.models import Bookmark, PrespecNoticeLink
from app.results.checker import Change
from app.results.prespec import find_notices
from tests.conftest import NOW
from tests.fakes.g2b import prespec_item, regular_item
from tests.helpers import create_user, seed

ORG = "한국환경산업기술원"
TITLE = "환경 데이터 플랫폼 구축"


async def _prespec(deps, reg="R26BD00100001", *, ago=timedelta(days=10), title=TITLE) -> int:
    it = prespec_item(reg, NOW - ago, title=title)
    it["rlDminsttNm"] = ORG
    (pid,) = await seed(deps, "prespec", it)
    return pid


async def _notice(deps, no, *, reg="", ago=timedelta(days=2), title=TITLE, org=ORG) -> int:
    it = regular_item(no, NOW - ago, title=title)
    it["bfSpecRgstNo"] = reg
    it["dminsttNm"] = org
    (bid,) = await seed(deps, "regular", it)
    return bid


async def _bookmark(deps, email, bid_id, **kw) -> int:
    uid = await create_user(deps.db, email)
    async with deps.db.transaction() as s:
        await s.execute(
            insert(Bookmark).values(
                user_id=uid, bid_id=bid_id, created_at=NOW - timedelta(days=5), **kw
            )
        )
    return uid


async def _bookmarks(deps, bid_id) -> dict[int, tuple[str, bool]]:
    async with deps.db.session() as s:
        rows = await s.execute(
            select(Bookmark.user_id, Bookmark.note, Bookmark.notify_result).where(
                Bookmark.bid_id == bid_id
            )
        )
        return {u: (n, on) for u, n, on in rows.all()}


async def _link(deps, pid) -> PrespecNoticeLink | None:
    async with deps.db.session() as s:
        return await s.get(PrespecNoticeLink, pid)


async def test_links_by_number_and_bookmarks_notice(deps):
    pid = await _prespec(deps)
    a = await _bookmark(deps, "a@corp.example", pid, note="제안 준비")
    b = await _bookmark(deps, "b@corp.example", pid, notify_result=False)
    nid = await _notice(deps, "R26BK93000001", reg="R26BD00100001")

    assert await find_notices(deps, NOW) == [Change(pid, "notice")]
    link = await _link(deps, pid)
    assert link is not None
    assert (link.notice_bid_id, link.found_at, link.by_title) == (nid, NOW, False)
    assert await _bookmarks(deps, nid) == {a: ("제안 준비", True), b: ("", False)}


async def test_number_inside_comma_list(deps):
    pid = await _prespec(deps)
    await _bookmark(deps, "a@corp.example", pid)
    nid = await _notice(deps, "R26BK93000001", reg="R26BD00999999, R26BD00100001")
    assert await find_notices(deps, NOW) == [Change(pid, "notice")]
    assert (await _link(deps, pid)).notice_bid_id == nid  # type: ignore[union-attr]


async def test_earliest_of_several_numbered_notices(deps):
    pid = await _prespec(deps)
    await _bookmark(deps, "a@corp.example", pid)
    await _notice(deps, "R26BK93000002", reg="R26BD00100001", ago=timedelta(days=1))
    first = await _notice(deps, "R26BK93000001", reg="R26BD00100001", ago=timedelta(days=3))
    await find_notices(deps, NOW)
    assert (await _link(deps, pid)).notice_bid_id == first  # type: ignore[union-attr]


async def test_title_fallback_marks_by_title(deps):
    pid = await _prespec(deps)
    await _bookmark(deps, "a@corp.example", pid)
    nid = await _notice(deps, "R26BK93000001", title="환경 데이터  플랫폼 구축(재공고)")
    await _notice(deps, "R26BK93000002", title=TITLE, org="다른 기관")
    assert await find_notices(deps, NOW) == [Change(pid, "notice")]
    link = await _link(deps, pid)
    assert link is not None and (link.notice_bid_id, link.by_title) == (nid, True)


async def test_fallback_skips_notice_with_other_reg_no_or_before_prespec(deps):
    pid = await _prespec(deps)
    await _bookmark(deps, "a@corp.example", pid)
    await _notice(deps, "R26BK93000001", reg="R26BD00999999")  # 다른 사전규격의 본공고
    await _notice(deps, "R26BK93000002", ago=timedelta(days=30))  # 사전규격보다 먼저 올라온 공고
    assert await find_notices(deps, NOW) == []
    assert await _link(deps, pid) is None


async def test_ignores_prespec_older_than_90_days(deps):
    pid = await _prespec(deps, ago=timedelta(days=91))
    await _bookmark(deps, "a@corp.example", pid)
    await _notice(deps, "R26BK93000001", reg="R26BD00100001")
    assert await find_notices(deps, NOW) == []


async def test_existing_notice_bookmark_untouched(deps):
    pid = await _prespec(deps)
    uid = await _bookmark(deps, "a@corp.example", pid, note="사전규격 메모")
    nid = await _notice(deps, "R26BK93000001", reg="R26BD00100001")
    async with deps.db.transaction() as s:
        await s.execute(
            insert(Bookmark).values(user_id=uid, bid_id=nid, note="내 메모", notify_result=False)
        )
    await find_notices(deps, NOW)
    assert await _bookmarks(deps, nid) == {uid: ("내 메모", False)}


async def test_found_once(deps):
    pid = await _prespec(deps)
    await _bookmark(deps, "a@corp.example", pid)
    await _notice(deps, "R26BK93000001", reg="R26BD00100001")
    assert await find_notices(deps, NOW) == [Change(pid, "notice")]
    assert await find_notices(deps, NOW + timedelta(minutes=5)) == []


async def test_no_bookmark_no_link(deps):
    pid = await _prespec(deps)
    await _notice(deps, "R26BK93000001", reg="R26BD00100001")
    assert await find_notices(deps, NOW) == []
    assert await _link(deps, pid) is None
