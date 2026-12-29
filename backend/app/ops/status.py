"""수집 상태 조회. /readyz와 경보 점검이 같이 쓴다 (§11.7)."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Literal

from sqlalchemy import func, select, tuple_

from app.db.models import CollectorRun
from app.deps import Deps

CollectorState = Literal["ok", "stale", "never"]


async def last_collector_ok(deps: Deps) -> datetime | None:
    """공고 수집(regular·prespec)만 본다. 낙찰 수집(awards)이 공고 수집 중단을 가리지 않게."""
    async with deps.db.session() as s:
        last: datetime | None = await s.scalar(
            select(func.max(CollectorRun.finished_at)).where(
                CollectorRun.status == "ok", CollectorRun.source.in_(("regular", "prespec"))
            )
        )
    return last


# 하루 한 번 도는 수집(nara-collector-awards). 10분 주기 수집은 collector_stale이 본다
DAILY_RUNS = {
    ("awards", "incremental"): "낙찰 최근분",
    ("awards", "backfill"): "낙찰 과거분",
    ("contracts", "incremental"): "계약 최근분",
    ("contracts", "backfill"): "계약 과거분",
    ("openings", "incremental"): "개찰 결과 최근분",
    ("openings", "backfill"): "개찰 결과 과거분",
    ("status", "backfill"): "개찰 상태 과거분",
}
DAILY_LOOKBACK = timedelta(hours=36)  # 할 일이 없으면 기록이 안 생긴다 → 옛 실패는 보지 않는다
DAILY_MAX_RUN = timedelta(hours=21)  # 유닛 시간 상한 20시간(TimeoutStartSec)보다 길면 끊긴 것


async def failed_daily_runs(deps: Deps) -> list[tuple[str, str, str]]:
    """(source, mode, 사유): 소스·모드마다 마지막 실행이 실패했거나 도중에 끊긴 것."""
    now = deps.clock()
    r = CollectorRun
    async with deps.db.session() as s:
        rows = await s.scalars(
            select(r)
            .where(
                tuple_(r.source, r.mode).in_(list(DAILY_RUNS)),
                r.started_at >= now - DAILY_LOOKBACK,
            )
            .distinct(r.source, r.mode)
            .order_by(r.source, r.mode, r.id.desc())
        )
        latest = rows.all()
    out = []
    for run in latest:
        if run.status == "failed":
            out.append((run.source, run.mode, (run.error or "사유 기록 없음")[:200]))
        elif run.status == "running" and now - run.started_at > DAILY_MAX_RUN:
            out.append((run.source, run.mode, "끝나지 않고 중단됨"))
    return out


def collector_state(deps: Deps, last_ok: datetime | None) -> CollectorState:
    if last_ok is None:
        return "never"
    limit = timedelta(hours=deps.settings.alert_collector_stale_h)
    return "ok" if deps.clock() - last_ok <= limit else "stale"
