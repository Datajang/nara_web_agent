"""개찰 상태: 늦게 입력된 결과를 잡는 조회 [미확인] 확인 (2026-11-30).

증분은 개찰일시(inqryDiv=3) 어제·오늘만 받는다. 협상 공고는 결과가 개찰 며칠 뒤 입력돼 빠진다
(개찰 4~10일 전 협상 공고 52%에 상태 행 없음).
문서의 inqryDiv=1 '등록일시'가 결과 입력 시각(inptDt)인지: 같은 1시간 창을 inqryDiv=1·3으로 받아
(a) R26BK01820455(개찰 11-26, 입력 11-30 09:30경)가 1에만 나오는지
(b) 1의 행들의 inptDt가 창 안인지 (c) 개찰일시가 며칠 전인 행이 얼마나 되는지 본다. 호출 2회.
서비스키는 출력하지 않는다(규칙 4).

실행(운영 키): sudo -n -u nara /opt/nara/venv/bin/python - --env-file /etc/nara/nara.env \
  < scripts/probe_status_input_div.py
"""

from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import unquote

import httpx
from dotenv import dotenv_values

KST = timezone(timedelta(hours=9))
URL = "http://apis.data.go.kr/1230000/as/ScsbidInfoService/getOpengResultListInfoServc"
BGN, END = datetime(2026, 11, 30, 9, 0, tzinfo=KST), datetime(2026, 11, 30, 9, 59, tzinfo=KST)
TARGET = "R26BK01820455"


async def fetch(http: httpx.AsyncClient, key: str, div: str) -> tuple[Any, list[dict]]:
    params = {
        "ServiceKey": key,
        "type": "json",
        "inqryDiv": div,
        "inqryBgnDt": BGN.strftime("%Y%m%d%H%M"),
        "inqryEndDt": END.strftime("%Y%m%d%H%M"),
        "numOfRows": "999",
        "pageNo": "1",
    }
    r = await http.get(URL, params=params, timeout=90)
    body = r.json()["response"]
    b = body.get("body") or {}
    items: Any = b.get("items") or []
    if isinstance(items, dict):
        items = items.get("item") or []
    return b.get("totalCount"), items if isinstance(items, list) else [items]


def _dt(s: Any) -> datetime | None:
    try:
        return datetime.strptime(str(s)[:16], "%Y-%m-%d %H:%M").replace(tzinfo=KST)
    except ValueError:
        return None


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--env-file", default="../.env")
    env = dotenv_values(ap.parse_args().env_file)
    key = unquote(str(env.get("NARA_AWARD_API_KEY") or env.get("NARA_API_KEY")))
    async with httpx.AsyncClient() as http:
        for div in ("1", "3"):
            total, items = await fetch(http, key, div)
            inside = sum(1 for i in items if (d := _dt(i.get("inptDt"))) and BGN <= d <= END)
            opened = sum(1 for i in items if (d := _dt(i.get("opengDt"))) and BGN <= d <= END)
            lag = Counter(
                min((d - o).days, 10)
                for i in items
                if (d := _dt(i.get("inptDt"))) and (o := _dt(i.get("opengDt")))
            )
            hit = [
                (i.get("bidNtceOrd"), i.get("progrsDivCdNm"), i.get("opengDt"), i.get("inptDt"))
                for i in items
                if i.get("bidNtceNo") == TARGET
            ]
            print(f"inqryDiv={div}: total {total} 받은 {len(items)}")
            print(f"  입력일시가 창 안 {inside}, 개찰일시가 창 안 {opened}")
            print(f"  입력-개찰 일수(10=10일 이상) {dict(sorted(lag.items()))}")
            print(f"  {TARGET}: {hit}")


asyncio.run(main())
