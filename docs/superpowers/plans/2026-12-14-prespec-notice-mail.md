# 사전규격 → 본공고 알림 메일 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 북마크한 사전규격의 본공고가 수집되면 북마크한 사람에게 본공고를 자동 북마크하고 메일 1통을 보낸다.

**Architecture:** 결과 메일 타이머(`python -m app.results`, 5분)에 DB만 보는 단계 `find_notices`를 더한다. 찾은 연결은
`prespec_notice_links`에 남기고, 메일은 기존 `bid_result_mails` 대기열(stage `notice`, bid_id=사전규격)로 보낸다.

**Tech Stack:** FastAPI·async SQLAlchemy·PostgreSQL 16·Alembic, Vue 3·vitest.

**Spec:** `docs/superpowers/specs/2026-12-14-prespec-notice-mail-design.md` (근거 `docs/decisions/2026-12-14-prespec-to-notice-link.md`)

## Global Constraints
- G2B 호출 없음(DB만). UI 문구 한국어, 식별자 영어. DB 변경은 Alembic(0017)만. docs 파일 80줄 이하.
- 대상 기간 `NOTICE_DAYS = 90`(사전규격 `notice_at` 기준). 메일 제목 `[{SERVICE_NAME}] 본공고가 올라왔어요: {본공고 사업명}`.
- 받는 조건은 결과 메일과 같다: 북마크 `notify_result` ∧ `users.result_mail` ∧ 활성 ∧ 북마크 `created_at < found_at`.

## Review Focus
- 사전규격 번호가 같은 일반공고가 여럿(분할·재공고) → 공고일이 가장 이른 하나만 잇는다 (Task 2 테스트).
- 보조 규칙이 다른 사전규격 번호를 단 공고를 가져가면 안 됨 → `prespec_reg_no`가 빈 공고만 (Task 2).
- 본공고를 이미 북마크한 사람 → 북마크(메모·알림)를 덮지 않는다 (Task 2).
- 찾은 뒤 사전규격 북마크를 지운 사람 → 발송 직전 확인에서 cancelled (Task 3, 기존 `_eligible` 재사용).
- 같은 사전규격이 다음 실행에서 다시 잡히지 않음 → 링크가 있으면 대상에서 빠짐 (Task 2).

---

### Task 1: 데이터 — 0017, `PrespecNoticeLink`, stage 'notice'
**Files:** Create `backend/alembic/versions/0017_prespec_notice_links.py`; Modify `backend/app/db/models/shared.py`
(새 모델), `backend/app/db/models/personal.py:213`(CHECK), `backend/app/db/models/__init__.py`; Test `tests/integration/test_result_models.py`.
**Produces:** `PrespecNoticeLink(prespec_bid_id: int PK FK bids CASCADE, notice_bid_id: int FK bids CASCADE,
found_at: datetime, by_title: bool server_default false)`, 표 이름 `prespec_notice_links`. `bid_result_mails.stage IN ('opened','final','renotice','notice')`.
- [ ] 테스트 `test_prespec_notice_link_and_notice_stage`: 링크 한 줄 넣고 읽힘, `BidResultMail(stage="notice")` 저장됨. 실패 확인.
- [ ] 모델·마이그레이션(upgrade: 표 생성 + CHECK 교체 / downgrade: stage='notice' 줄 삭제 → CHECK 원복 → 표 삭제). 통과 확인(`test_schema`의 모델-마이그레이션 일치 검사 포함).

### Task 2: 찾기·자동 북마크 — `app/results/prespec.py`
**Files:** Create `backend/app/results/prespec.py`, `tests/integration/test_result_prespec.py`; Modify `app/results/checker.py:36`
(`Stage`에 `"notice"`), `app/results/schedule.py`(`NOTICE_DAYS = 90`).
**Consumes:** Task 1 모델, `checker.Change`, `checker.same_title`.
**Produces:** `async def find_notices(deps: Deps, now: datetime) -> list[Change]` — 새로 찾은 사전규격마다 `Change(prespec_bid_id, "notice")`.
- 대상: prespec 공고 중 북마크 있음 ∧ 링크 없음 ∧ `notice_at >= now - 90일`.
- 번호: `source='regular'` ∧ `prespec_reg_no`를 쉼표로 나눠 strip한 목록에 사전규격 `bid_no` 포함 → `notice_at` 가장 이른 것.
- 보조: `prespec_reg_no` 비었거나 NULL ∧ `notice_at >= 사전규격 notice_at` ∧ `same_title` ∧ 기관 같음
  (사전규격 `raw.rlDminsttNm` 없으면 `raw.orderInsttNm` ↔ 공고 `raw.dminsttNm` 없으면 `org_name`, 띄어쓰기 무시) → `by_title=True`.
- 찾으면 링크 저장(found_at=now) + 그 사전규격 북마크마다 본공고 북마크 `INSERT … ON CONFLICT (user_id,bid_id) DO NOTHING`
  (note·notify_result 복사, created_at=now). 한 트랜잭션.
- [ ] 테스트(각각 실패 확인 후 구현): `test_links_by_number_and_bookmarks_notice`(메모·notify 복사, Change 반환),
  `test_earliest_of_several_numbered_notices`, `test_title_fallback_marks_by_title`, `test_fallback_skips_notice_with_other_reg_no`,
  `test_ignores_prespec_older_than_90_days`, `test_existing_notice_bookmark_untouched`, `test_found_once`(두 번째 실행 빈 목록),
  `test_no_bookmark_no_link`.
- [ ] 구현 → 통과.

### Task 3: 메일 — 받는 사람·문안·발송
**Files:** Modify `app/results/dispatch.py`, `app/results/mail.py`; Test `tests/integration/test_result_dispatch.py`, `tests/unit/test_result_mail.py`(있는 파일에 추가, 없으면 생성).
**Consumes:** Task 1·2. **Produces:** `mail.NoticeView(prespec_title, title, notice_ref, org, budget, deadline_at, opening_at, by_title, auto_bookmarked: bool)`,
`load_notice_view(s, prespec_bid_id, user_id) -> NoticeView`, `render_notice(view, to, app_origin, service_name) -> Mail`.
- `recipients`: stage `notice`면 감지 시각은 링크 `found_at`. `deliver`: stage `notice`면 `render_notice`(사람마다 auto_bookmarked가 다르므로 캐시 키에 user 포함).
- 문안: 본문 첫 줄 `사전규격 '{prespec_title}'의 본공고가 올라왔어요.`, 사업명(기관)·예산·입찰 마감·개찰 일시(KST `MM-DD HH:MM`, 없으면 '-'),
  `auto_bookmarked`면 `북마크에 자동으로 추가했어요. 개찰·낙찰 결과도 메일로 알려 드려요.`, `by_title`이면
  `사전규격 번호가 없어 사업명·수요기관이 같은 공고로 찾았어요. 맞는지 확인해 주세요.`, 링크 라벨 `공고 보기` → `/bids/{notice_ref}`, 끝 줄 FOOTER.
- [ ] 테스트: `test_notice_mail_sent_once_to_prespec_bookmarkers`, `test_notice_mail_skips_bookmark_after_found`, `test_notice_render_by_title_and_auto_bookmark`(unit). 실패 → 구현 → 통과.

### Task 4: 타이머 연결
**Files:** Modify `app/results/__main__.py`(deliver → **find_notices** → sync_watches → …, `enqueue`에 notice Change도), Test `tests/integration/test_result_run.py`.
- [ ] 테스트 `test_run_once_links_notice_mails_and_starts_result_watch`: 사전규격 북마크 + 본공고(개찰일 있음) → run_once 한 번에 메일 1통, 본공고 북마크·결과 감시 생김. 실패 → 구현 → 통과.

### Task 5: 화면·문서
**Files:** `frontend/src/views/LibraryView.vue:256`(체크박스를 사전규격에도, 라벨 `copy.resultMail.libraryToggleNotice = '본공고 알림'`),
`frontend/src/copy.ts`(`accountHint`에 '사전규격의 본공고 소식' 추가), `frontend/tests/resultMail.test.ts`; 문서 `docs/RESULT_MAIL.md`(메일 ④·순서),
`docs/PROGRESS_ops_feedback_2.md`(새 파일, rc27~) + `CLAUDE.md` 문서 지도.
- [ ] vitest: 사전규격 카드에 '본공고 알림' 체크박스, 바꾸면 PATCH. 실패 → 구현 → 통과.
- [ ] 전체 검사(ruff·format·mypy·pytest, 프론트 lint·typecheck·test·build) 통과.
