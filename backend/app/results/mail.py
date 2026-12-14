"""결과 메일 문안 (설계 2026-11-25). 텍스트+HTML. 업체명·사업명은 HTML에서 이스케이프한다.

메일 종류: opened(개찰 결과) · awarded(낙찰 결과) · failed(유찰) · renotice(재공고가 올라왔어요).
본공고 메일(사전규격의 본공고가 올라왔어요, 2026-12-14)은 NoticeView·render_notice로 따로 만든다.
경쟁사 투찰가는 분류마다 상위 10곳 + '외 N곳'. 협상계약이면 기술·가격·총점.
분류가 여럿이면 낙찰자·우리 순위도 분류마다(분류마다 마지막 재입찰 차수).
"""

from __future__ import annotations

import html as _html
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.mail import Mail
from app.db.models import Bid, BidAward, BidParticipant, BidResultWatch, Bookmark, PrespecNoticeLink
from app.g2b.mapper import parse_kst
from app.llm.versions import bid_ref

Kind = Literal["opened", "awarded", "failed", "renotice"]
TOP = 10
FOOTER = "결과 메일은 설정 > 계정에서 끌 수 있어요."
_SUBJECT = {
    "opened": "개찰 결과",
    "awarded": "낙찰 결과",
    "failed": "유찰",
    "renotice": "재공고가 올라왔어요",
}


@dataclass(frozen=True)
class RankRow:
    rank: int | None
    name: str
    bid_amount: int | None
    scores: tuple[float, float, float] | None  # 기술·가격·총점(협상계약)
    remark: str | None
    clsfc: str


@dataclass(frozen=True)
class AwardLine:
    clsfc: str
    winner: str | None
    amount: int | None


@dataclass(frozen=True)
class ResultView:
    title: str
    bid_ref: str
    org: str | None
    rows: list[RankRow]
    our_rank: str
    awards: list[AwardLine]
    kind: Kind
    renotice_ref: str | None
    negotiated: bool


def _won(v: int | None) -> str:
    return "-" if v is None else f"{v:,}원"


def _row_text(r: RankRow) -> str:
    rank = f"{r.rank}위" if r.rank is not None else f"순위 없음({r.remark or '-'})"
    s = f"{rank} {r.name} {_won(r.bid_amount)}"
    if r.scores is not None:
        t, p, total = r.scores
        s += f" (기술 {t:.2f} · 가격 {p:.2f} · 총점 {total:.2f})"
    return s


def _groups(rows: list[RankRow]) -> list[tuple[str, list[RankRow]]]:
    out: dict[str, list[RankRow]] = {}
    for r in rows:
        out.setdefault(r.clsfc, []).append(r)
    return sorted(out.items())


def _lines(v: ResultView) -> list[str]:
    """본문 줄(텍스트·HTML 공통). 링크는 따로 붙인다."""
    head = f"{v.title}" + (f" ({v.org})" if v.org else "")
    out = [head, ""]
    if v.kind == "failed":
        out += ["유찰되었어요. 같은 사업의 재공고가 올라오면 다시 알려드려요."]
    elif v.kind == "renotice":
        out += ["유찰된 공고의 재공고가 올라왔어요. 새 공고를 북마크하면 그 결과도 메일로 받아요."]
    else:
        if v.kind == "awarded":
            many = len(v.awards) > 1
            for a in v.awards or [AwardLine("0", None, None)]:
                tag = f"[분류 {a.clsfc}] " if many else ""
                out += [f"{tag}낙찰자: {a.winner or '-'} · 낙찰금액 {_won(a.amount)}"]
        elif v.rows:
            first = min(
                (r for r in v.rows if r.rank is not None), key=lambda r: r.rank or 0, default=None
            )
            if first is not None:
                out += [f"1순위(낙찰 예정자): {first.name} · {_won(first.bid_amount)}"]
        out += [f"우리 회사: {v.our_rank}"]
        groups = _groups(v.rows)
        for clsfc, rows in groups:
            out += [""] + ([f"[분류 {clsfc}]"] if len(groups) > 1 else [])
            out += [_row_text(r) for r in rows[:TOP]]
            if len(rows) > TOP:
                out += [f"외 {len(rows) - TOP}곳"]
    return out


def render(view: ResultView, to: str, app_origin: str, service_name: str) -> Mail:
    origin = app_origin.rstrip("/")
    link = f"{origin}/bids/{view.renotice_ref or view.bid_ref}"
    label = "재공고 보기" if view.kind == "renotice" else "공고 보기"
    return _mail(
        to, _lines(view), link, label, origin, service_name, _SUBJECT[view.kind], view.title
    )


def _mail(
    to: str,
    lines: list[str],
    link: str,
    label: str,
    origin: str,
    service_name: str,
    subject_head: str,
    title: str,
) -> Mail:
    settings_link = f"{origin}/settings/account"
    body = "\n".join([*lines, "", f"{label}: {link}", "", f"{FOOTER} {settings_link}"])
    e = _html.escape
    p = 'style="margin:0 0 8px;font-size:14px;line-height:1.6;color:#1f2937"'
    paras = "".join(f"<p {p}>{e(x)}</p>" if x else "<br>" for x in lines)
    html = (
        '<!doctype html><html lang="ko"><body style="margin:0;padding:24px;background:#f3f4f6">'
        '<div style="max-width:560px;margin:0 auto;padding:24px;background:#ffffff;'
        'border-radius:8px">'
        f'<p style="margin:0 0 16px;font-size:13px;color:#6b7280">{e(service_name)}</p>'
        f"{paras}"
        f'<p style="margin:16px 0"><a href="{e(link, quote=True)}" style="color:#2563eb">'
        f"{e(label)}</a></p>"
        f'<p style="margin:16px 0 0;font-size:13px;color:#6b7280">{e(FOOTER)} '
        f'<a href="{e(settings_link, quote=True)}" style="color:#6b7280">설정 열기</a></p>'
        "</div></body></html>"
    )
    one_line = " ".join(title.split())  # 메일 제목은 줄바꿈 금지
    subject = f"[{service_name}] {subject_head}: {one_line}"
    return Mail(to=to, subject=subject, body=body, html=html)


def _rank_row(p: BidParticipant) -> RankRow:
    scores = None
    if p.tech_score is not None and p.price_score is not None and p.total_score is not None:
        scores = (float(p.tech_score), float(p.price_score), float(p.total_score))
    return RankRow(p.rank, p.name or p.bizno, p.bid_amount, scores, p.remark, p.bid_clsfc_no)


async def load_view(s: AsyncSession, bid_id: int, our_bizno: str | None, kind: Kind) -> ResultView:
    """DB에서 메일 내용을 모은다. 분류마다 마지막 재입찰 차수의 개찰 순위를 쓴다."""
    bid = await s.get_one(Bid, bid_id)
    w = await s.get_one(BidResultWatch, bid_id)
    parts = (
        await s.execute(
            select(BidParticipant).where(
                BidParticipant.bid_ntce_no == bid.bid_no,
                BidParticipant.bid_ntce_ord == w.notice_ord,
            )
        )
    ).scalars()
    last_rbid: dict[str, str] = {}
    plist = list(parts)
    for p in plist:
        last_rbid[p.bid_clsfc_no] = max(last_rbid.get(p.bid_clsfc_no, ""), p.rbid_no)
    rows = sorted(
        (p for p in plist if p.rbid_no == last_rbid[p.bid_clsfc_no]),
        key=lambda p: (p.bid_clsfc_no, p.rank is None, p.rank or 0, p.name or ""),
    )
    rank_rows = [_rank_row(p) for p in rows]
    awards: dict[str, BidAward] = {}
    for a in (
        await s.execute(
            select(BidAward)
            .where(BidAward.bid_ntce_no == bid.bid_no, BidAward.bid_ntce_ord == w.notice_ord)
            .order_by(BidAward.bid_clsfc_no, BidAward.rbid_no.desc())
        )
    ).scalars():
        awards.setdefault(a.bid_clsfc_no, a)  # 분류마다 마지막 재입찰 차수
    return ResultView(
        title=bid.title,
        bid_ref=bid_ref(bid.id),
        org=bid.org_name,
        rows=rank_rows,
        our_rank=_our_rank(rows, our_bizno),
        awards=[AwardLine(k, a.winner_name, a.award_amount) for k, a in sorted(awards.items())],
        kind=kind,
        renotice_ref=bid_ref(w.renotice_bid_id) if w.renotice_bid_id else None,
        negotiated=any(r.scores is not None for r in rank_rows),
    )


def _our_rank(rows: list[BidParticipant], our_bizno: str | None) -> str:
    """'2위 / 5곳'. 분류가 여럿이면 참가한 분류마다 '분류 1 2위 / 5곳 · 분류 2 …'."""
    mine = [p for p in rows if our_bizno and p.bizno == our_bizno]
    if not mine:
        return "미참가"
    many = len({p.bid_clsfc_no for p in rows}) > 1
    parts = []
    for p in mine:
        n = sum(1 for r in rows if r.bid_clsfc_no == p.bid_clsfc_no)
        one = f"{p.rank}위 / {n}곳" if p.rank is not None else f"순위 없음({p.remark or '-'})"
        parts.append(f"분류 {p.bid_clsfc_no} {one}" if many else one)
    return " · ".join(parts)


KST = timezone(timedelta(hours=9))
NOTICE_SUBJECT = "본공고가 올라왔어요"
BY_TITLE_NOTE = "사전규격 번호가 없어 사업명·수요기관이 같은 공고로 찾았어요. 맞는지 확인해 주세요."


@dataclass(frozen=True)
class NoticeView:
    """본공고 메일(사전규격 → 본공고, 2026-12-14).

    auto_bookmarked: 받는 사람의 본공고 북마크 알림이 켜짐."""

    prespec_title: str
    title: str
    notice_ref: str
    org: str | None
    budget: int | None
    deadline_at: datetime | None
    opening_at: datetime | None
    by_title: bool
    auto_bookmarked: bool


def _kst(at: datetime | None) -> str:
    return "-" if at is None else at.astimezone(KST).strftime("%m-%d %H:%M")


def _notice_lines(v: NoticeView) -> list[str]:
    out = [f"사전규격 '{v.prespec_title}'의 본공고가 올라왔어요.", ""]
    out += [v.title + (f" ({v.org})" if v.org else "")]
    out += [f"예산 {_won(v.budget)} · 입찰 마감 {_kst(v.deadline_at)} · 개찰 {_kst(v.opening_at)}"]
    if v.by_title:
        out += [
            "",
            "사전규격 번호가 없어 사업명·수요기관이 같은 공고로 찾았어요. 맞는지 확인해 주세요.",
        ]
    if v.auto_bookmarked:
        out += ["", "북마크에 자동으로 추가했어요. 개찰·낙찰 결과도 메일로 알려 드려요."]
    return out


def render_notice(view: NoticeView, to: str, app_origin: str, service_name: str) -> Mail:
    origin = app_origin.rstrip("/")
    link = f"{origin}/bids/{view.notice_ref}"
    lines = _notice_lines(view)
    return _mail(to, lines, link, "공고 보기", origin, service_name, NOTICE_SUBJECT, view.title)


async def load_notice_view(s: AsyncSession, prespec_bid_id: int, user_id: int) -> NoticeView:
    link = await s.get_one(PrespecNoticeLink, prespec_bid_id)
    pre = await s.get_one(Bid, prespec_bid_id)
    bid = await s.get_one(Bid, link.notice_bid_id)
    notify = await s.scalar(
        select(Bookmark.notify_result).where(Bookmark.user_id == user_id, Bookmark.bid_id == bid.id)
    )
    return NoticeView(
        prespec_title=pre.title,
        title=bid.title,
        notice_ref=bid_ref(bid.id),
        org=bid.org_name,
        budget=bid.budget,
        deadline_at=bid.deadline_at,
        opening_at=parse_kst(str((bid.raw or {}).get("opengDt") or "")),
        by_title=link.by_title,
        auto_bookmarked=bool(notify),
    )
