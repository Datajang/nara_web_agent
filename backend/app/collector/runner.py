"""수집기 모드 실행 (SPEC §5.3): backfill(과거로 1일 단위), incremental(30분 겹침), fill(요청 중
보충).

창 하나가 끝까지 성공해야 경계를 옮기고, 경계 갱신과 upsert는 같은 트랜잭션이다.
실패하면 경계는 그대로 두고 collector_runs.status=failed, 오류는 마스킹해 남긴다.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.collector import coverage
from app.collector.upsert import upsert_bids
from app.collector.windows import split_windows
from app.db.models import CollectorRun, UsageLog
from app.deps import Deps
from app.g2b.client import G2BClient, G2BError, collect_shortfalls, count_calls
from app.g2b.mapper import to_record

log = logging.getLogger(__name__)
INCREMENTAL_OVERLAP = timedelta(minutes=30)
FILL_MAX_DAYS = 31
FILL_MAX_CALLS = 40


@dataclass
class RunResult:
    status: str
    fetched: int = 0
    inserted: int = 0
    updated: int = 0
    g2b_calls: int = 0
    error: str | None = None


# 창 하나의 응답 항목을 저장하고 (새로 넣은 수, 바뀐 수)를 돌려준다.
# 같은 트랜잭션에서 경계가 옮겨진다
Store = Callable[[AsyncSession, list[dict[str, Any]]], Awaitable[tuple[int, int]]]


def bid_store(source: str) -> Store:
    async def store(s: AsyncSession, items: list[dict[str, Any]]) -> tuple[int, int]:
        stats = await upsert_bids(s, [to_record(source, it) for it in items])
        return stats.inserted, stats.updated

    return store


def _client(deps: Deps) -> G2BClient:
    if deps.g2b is None:
        raise RuntimeError("G2B 클라이언트가 없습니다")
    return deps.g2b


def crash_note(g2b: G2BClient, e: Exception) -> str:
    """수집 이력에 남길 오류 한 줄. DB 오류는 SQL·값을 빼고 원인만."""
    cause = e.orig if isinstance(e, DBAPIError) and e.orig is not None else e
    return g2b.mask(f"{type(e).__name__}: {cause}")[:300]


async def finish_run(
    deps: Deps, run_id: int, source: str, result: RunResult, *, usage: bool = True
) -> None:
    """수집 이력을 닫고 호출 수를 남긴다. 예외로 죽을 때도 부른다(running으로 남지 않게)."""
    async with deps.db.transaction() as s:
        await s.execute(
            update(CollectorRun)
            .where(CollectorRun.id == run_id)
            .values(
                status=result.status,
                fetched=result.fetched,
                inserted=result.inserted,
                updated=result.updated,
                g2b_calls=result.g2b_calls,
                error=result.error,
                finished_at=func.now(),
            )
        )
        if usage:
            # cache.source: 소스별 예산(낙찰·개찰 몫)이 이 기록으로 오늘 호출 수를 센다 (§15.4)
            s.add(UsageLog(event="collector", g2b_calls=result.g2b_calls, cache={"source": source}))
    if usage and deps.g2b is not None:
        deps.g2b.settle(result.g2b_calls, source)


async def _collect(
    deps: Deps,
    source: str,
    mode: str,
    windows: list[tuple[datetime, datetime]],
    max_calls: int | None = None,
    store: Store | None = None,
    cap_status: str = "failed",
) -> RunResult:
    """창들을 순서대로 수집. 창마다 upsert+경계 이동을 한 트랜잭션으로 커밋, 첫 실패에서 멈춘다.

    예산 초과(G2BBudgetExceeded)·일부 페이지만 받음(G2BIncomplete)도 G2BError라 같은 경로로 멈춘다.
    """
    g2b = _client(deps)
    store = store or bid_store(source)
    result = RunResult(status="ok")
    async with deps.db.transaction() as s:
        run = CollectorRun(
            source=source,
            mode=mode,
            window_from=min(w[0] for w in windows),
            window_to=max(w[1] for w in windows),
        )
        s.add(run)
        await s.flush()
        run_id = run.id
    usage = mode != "fill"  # fill은 검색 요청의 usage_logs에 합산된다
    with count_calls() as calls, collect_shortfalls() as notes:
        try:
            for start, end in windows:
                if max_calls is not None and calls.value >= max_calls:
                    # cap_status='ok': 하루 몫을 정해 나눠 받는 백필(계약)은 상한이 정상 종료다
                    result.status, result.error = cap_status, f"호출 상한 {max_calls}회 도달"
                    break
                try:
                    items = await g2b.fetch(source, start, end)
                except G2BError as e:
                    result.status, result.error = "failed", g2b.mask(str(e))
                    log.warning("수집 실패 %s %s %s~%s: %s", source, mode, start, end, result.error)
                    break
                async with deps.db.transaction() as s:
                    inserted, updated = await store(s, items)
                    await coverage.extend(s, source, start, end)
                result.fetched += len(items)
                result.inserted += inserted
                result.updated += updated
        except Exception as e:
            result.status, result.error = "failed", crash_note(g2b, e)
            result.g2b_calls = calls.value
            await finish_run(deps, run_id, source, result, usage=usage)
            raise
    result.g2b_calls = calls.value
    if notes:  # G2B가 건수보다 1행 덜 준 창(결함)은 넘어가되 수집 이력에 남긴다
        msg = f"G2B 행 누락 허용 {len(notes)}곳: " + "; ".join(notes[:3])
        result.error = f"{result.error} / {msg}" if result.error else msg
    await finish_run(deps, run_id, source, result, usage=usage)
    return result


async def backfill(deps: Deps, source: str, days: int) -> RunResult:
    """현재에서 과거로 1일 단위. 이미 덮은 구간은 건너뛰고 covered_from을 과거로 확장한다(재개
    가능)."""
    now = deps.clock()
    async with deps.db.session() as s:
        cov = await coverage.get(s, source)
    start = now - timedelta(days=days)
    # 최신 쪽 빈 구간(covered_to~now)을 먼저, 그다음 과거 쪽(start~covered_from)
    gaps = coverage.missing(cov, start, now)
    windows = [
        w
        for gap in sorted(gaps, key=lambda g: g[1], reverse=True)
        for w in split_windows(*gap, timedelta(days=1), newest_first=True)
    ]
    if not windows:
        return RunResult(status="ok")
    return await _collect(deps, source, "backfill", windows)


async def incremental(deps: Deps, source: str) -> RunResult:
    now = deps.clock()
    async with deps.db.session() as s:
        cov = await coverage.get(s, source)
    if cov is None:
        return await backfill(deps, source, days=1)
    windows = split_windows(cov.covered_to - INCREMENTAL_OVERLAP, now, timedelta(days=1))
    return await _collect(deps, source, "incremental", windows)


async def fill(deps: Deps, source: str, start: datetime, end: datetime) -> bool:
    """검색 창의 빈 구간을 보충. 31일·40회 상한을 넘으면 가능한 만큼만 하고 False(incomplete)."""
    async with deps.db.session() as s:
        cov = await coverage.get(s, source)
    gaps = coverage.missing(cov, start, end)
    if not gaps:
        return True
    complete = True
    left = timedelta(days=FILL_MAX_DAYS)
    windows: list[tuple[datetime, datetime]] = []
    # 최근 쪽 빈 구간을 먼저. 각 구간은 커버리지 경계에서 바깥쪽으로 채워야 연속 구간이 유지된다.
    for gap_start, gap_end in sorted(gaps, key=lambda g: g[1], reverse=True):
        newer_side = cov is not None and gap_start >= cov.covered_to
        if gap_end - gap_start > left:
            complete = False
            if newer_side:
                gap_end = gap_start + left  # covered_to에서 앞으로
            else:
                gap_start = gap_end - left  # covered_from(또는 요청 끝)에서 뒤로
        if gap_end <= gap_start:
            break
        windows += split_windows(gap_start, gap_end, timedelta(days=1), newest_first=not newer_side)
        left -= gap_end - gap_start
    result = await _collect(deps, source, "fill", windows, max_calls=FILL_MAX_CALLS)
    return complete and result.status == "ok"
