"""사전규격 → 본공고 연결 [미확인] 확인 (2026-12-14).

북마크한 사전규격이 본공고로 올라오면 메일을 보내려면, 본공고를 사전규격과 이어야 한다.
본공고의 bfSpecRgstNo(사전규격 등록번호)로 충분한지 본다.

(a) 2026-10-15~10-29 등록 사전규격 중 그 뒤 본공고(~12-13)에 bfSpecRgstNo로 이어진 비율과 걸린 날수
(b) 사전규격 쪽 bidNtceNoList(본공고 번호 목록)가 채워진 비율, bfSpecRgstNo 연결과 얼마나 겹치는지
(c) 번호로 안 이어진 사전규격 중 같은 기관·같은 사업명(띄어쓰기 무시) 본공고가 있는 수
    = 번호 누락 추정
호출 약 60회(공고 7일 창·999건 페이지). 서비스키는 출력하지 않는다(규칙 4).

실행: cd backend && uv run python -m scripts.probe_prespec_link --env-file ../.env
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
BID = "http://apis.data.go.kr/1230000/ad/BidPublicInfoService02/getBidPblancListInfoServcPPSSrch02"
PRE = (
    "http://apis.data.go.kr/1230000/ao/HrcspSsstndrdInfoService/getPublicPrcureThngInfoServcPPSSrch"
)
PRE_FROM, PRE_TO = datetime(2026, 10, 15, tzinfo=KST), datetime(2026, 10, 30, tzinfo=KST)
BID_TO = datetime(2026, 12, 14, tzinfo=KST)


async def fetch_all(
    http: httpx.AsyncClient, url: str, key: str, start: datetime, end: datetime
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    page = 1
    while True:
        params = {
            "ServiceKey": key,
            "type": "json",
            "inqryDiv": "1",
            "inqryBgnDt": start.strftime("%Y%m%d%H%M"),
            "inqryEndDt": (end - timedelta(minutes=1)).strftime("%Y%m%d%H%M"),
            "numOfRows": "999",
            "pageNo": str(page),
        }
        r = await http.get(url, params=params, timeout=120)
        body = r.json()["response"]
        if str(body.get("header", {}).get("resultCode")) not in ("00", "0"):
            raise RuntimeError(f"G2B 오류: {body.get('header')}")
        b = body.get("body") or {}
        items: Any = b.get("items") or []
        if isinstance(items, dict):
            items = items.get("item") or []
        got = items if isinstance(items, list) else [items]
        out.extend(got)
        if not got or len(out) >= int(b.get("totalCount") or 0):
            return out
        page += 1


def _dt(s: Any) -> datetime | None:
    try:
        return datetime.strptime(str(s)[:16], "%Y-%m-%d %H:%M").replace(tzinfo=KST)
    except ValueError:
        return None


def _flat(s: Any) -> str:
    return "".join(str(s or "").split())


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--env-file", default="../.env")
    env = dotenv_values(ap.parse_args().env_file)
    key = unquote(str(env.get("NARA_API_KEY")))
    pre_key = unquote(str(env.get("NARA_PRESPEC_API_KEY") or env.get("NARA_API_KEY")))
    async with httpx.AsyncClient() as http:
        pres = await fetch_all(http, PRE, pre_key, PRE_FROM, PRE_TO)
        bids: dict[str, dict[str, Any]] = {}
        t = PRE_FROM
        while t < BID_TO:
            nxt = min(t + timedelta(days=7), BID_TO)
            for b in await fetch_all(http, BID, key, t, nxt):
                bids[str(b.get("bidNtceNo"))] = b  # 차수 여러 줄 → 공고당 하나
            t = nxt
    pre_by_no = {str(p.get("bfSpecRgstNo")): p for p in pres}
    print(f"사전규격 {len(pre_by_no)}건, 본공고(10-15~12-13) {len(bids)}건")
    with_no = [b for b in bids.values() if _flat(b.get("bfSpecRgstNo"))]
    print(f"본공고 중 bfSpecRgstNo 있음 {len(with_no)} ({len(with_no) / max(len(bids), 1):.0%})")

    linked: dict[str, dict[str, Any]] = {}
    for b in with_no:
        for no in str(b["bfSpecRgstNo"]).split(","):
            if no.strip() in pre_by_no:
                linked.setdefault(no.strip(), b)
    print(
        f"(a) 사전규격 중 본공고에 번호로 이어짐 {len(linked)} ({len(linked) / len(pre_by_no):.0%})"
    )
    lag = Counter()
    for no, b in linked.items():
        p, n = _dt(pre_by_no[no].get("rgstDt")), _dt(b.get("bidNtceDt"))
        if p and n:
            d = (n - p).days
            lag[
                "<0"
                if d < 0
                else "0-7"
                if d < 8
                else "8-14"
                if d < 15
                else "15-30"
                if d < 31
                else ">30"
            ] += 1
    print(f"    등록→본공고 날수 {dict(lag)}")

    listed = {no for no, p in pre_by_no.items() if _flat(p.get("bidNtceNoList"))}
    print(
        f"(b) 사전규격 bidNtceNoList 채워짐 {len(listed)} ({len(listed) / len(pre_by_no):.0%}),"
        f" 번호 연결과 겹침 {len(listed & linked.keys())}, 목록에만 {len(listed - linked.keys())}"
    )
    only_list = [
        n
        for no in listed - linked.keys()
        for n in str(pre_by_no[no]["bidNtceNoList"]).split(",")
        if n.strip() in bids
    ]
    print(f"    목록에만 있는 쪽 본공고가 이번 수집에 있음 {len(only_list)}")

    by_title: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for b in bids.values():
        by_title.setdefault((_flat(b.get("bidNtceNm")), _flat(b.get("dminsttNm"))), []).append(b)
    guess = 0
    for no, p in pre_by_no.items():
        if no in linked or no in listed:
            continue
        k = (_flat(p.get("prdctClsfcNoNm")), _flat(p.get("rlDminsttNm") or p.get("orderInsttNm")))
        if k in by_title:
            guess += 1
    print(f"(c) 번호·목록 모두 없는데 같은 사업명·기관 본공고 있음 {guess}")
    sample = next(iter(pres), {})
    print(f"    사전규격 필드: {sorted(k for k in sample if 'Nm' in k or 'No' in k or 'Dt' in k)}")


if __name__ == "__main__":
    asyncio.run(main())
