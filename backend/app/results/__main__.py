"""결과 메일 타이머(5분, nara-result-watch.timer) 한 번 실행 (설계 2026-11-25).

  python -m app.results

지난 대기열 발송(deliver) → 북마크한 사전규격의 본공고 찾기·자동 북마크(find_notices, DB만)
→ 감시 맞추기(sync_watches, 자동 북마크한 본공고도 여기서 감시가 생긴다)
→ 협상 공고 평가 일시(sync_eval_dates, 웹) → 확인할 때가 된 공고 확인(check_due, 시간 상한 있음)
→ 받을 사람 대기열(enqueue) → 발송(deliver). 확인이 느려도 지난 메일은 먼저 나간다.
G2B 호출 수는 usage_logs(event=collector, cache.source=result_watch)에 남아
결과 메일 몫 예산에 센다.
"""

from __future__ import annotations

import asyncio
import logging
import sys

from app.auth.mail import Mailer, build_mailer
from app.deps import Deps
from app.logging_setup import configure_logging
from app.results.checker import check_due
from app.results.dispatch import deliver, enqueue
from app.results.evaldate import sync_eval_dates
from app.results.prespec import find_notices
from app.results.watch import sync_watches
from app.runtime import real_deps

log = logging.getLogger(__name__)


async def run_once(deps: Deps, mailer: Mailer) -> tuple[int, int, int]:
    """(새 감시 수, 바뀐 공고 수, 보낸 메일 수)."""
    sent = await deliver(deps, mailer)
    now = deps.clock()
    notices = await find_notices(deps, now)
    async with deps.db.transaction() as s:
        created = await sync_watches(s, now)
    await sync_eval_dates(deps, now)
    changes = notices + await check_due(deps, now)
    async with deps.db.transaction() as s:
        await enqueue(s, changes)
    sent += await deliver(deps, mailer)
    return created, len(changes), sent


async def main() -> int:
    async with real_deps() as deps:
        created, changed, sent = await run_once(deps, build_mailer(deps.settings))
        log.info("결과 메일: 새 감시 %d · 바뀐 공고 %d · 보낸 메일 %d", created, changed, sent)
    return 0


if __name__ == "__main__":
    configure_logging()
    sys.exit(asyncio.run(main()))
