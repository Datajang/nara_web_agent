# 북마크 공고 결과 메일 (2026-11-25)

설계 `docs/superpowers/specs/2026-11-25-bid-result-mail-design.md`, 계획 `docs/superpowers/plans/2026-11-25-bid-result-mail.md`,
G2B 확인 `docs/decisions/2026-11-25-result-status-probe.md`. 코드 `backend/app/results/`.

## 무엇
북마크한 **일반공고**(사전규격 제외)의 결과가 G2B에 나오면 그 사람에게 메일. 개찰 결과 입력 지연은 p50 22분·p90 4시간,
입력되면 Open API에 바로 보인다 → 5분 타이머로 확인.

| 메일 | 언제 | 내용 |
|---|---|---|
| ① 개찰 결과 | 개찰결과 상태 '개찰완료' + 개찰완료 목록 있음 | 1순위(낙찰 예정자)·우리 순위·분류별 상위 10곳 투찰가(+외 N곳)·협상계약이면 점수 |
| ② 낙찰 결과 / 유찰 | 낙찰 행이 보임 / 모든 분류가 '유찰' | 낙찰자·낙찰금액(분류가 여럿이면 분류마다, +순위표) / 유찰 사실 |
| ③ 재공고가 올라왔어요 | 유찰 뒤 30일 안에 같은 수요기관·같은 사업명·`reNtceYn=Y` 공고가 수집됨(DB만) | 새 공고 링크 |
| ④ 본공고가 올라왔어요 | 북마크한 **사전규격**(등록 90일 안)의 본공고가 수집됨(DB만, `app/results/prespec.py`) | 본공고 요약·링크, 자동 북마크 안내 |

- 재입찰·재시담은 최종이 아니다(같은 공고에서 다시 개찰). 한 실행에서 개찰과 낙찰이 함께 보이면 ②만(순위표 포함)
- ② 때 그 실행에서 순위표를 받지 않았으면 한 번 더 받는다(① 뒤 한 분류만 재입찰된 경우). 우리 순위는 참가한 분류마다
- 받는 사람은 **감지한 실행에서** 정한다: 북마크 `notify_result` ∧ `users.result_mail` ∧ 활성 계정 ∧ 그 단계가 북마크
  **뒤에** 감지. `bid_result_mails`(UNIQUE)에 pending으로 넣고 감지 순서대로 보낸다. 보내기 직전에 꺼졌으면 cancelled,
  실패는 다음 실행(5분)에서 다시, 5번이면 failed. 감지 때 꺼 두었던 사람은 나중에 켜도 지난 결과를 받지 않는다
- 제목 `[{SERVICE_NAME}] 개찰 결과·낙찰 결과·유찰·재공고가 올라왔어요: {사업명}`, 끝에 '결과 메일은 설정 > 계정에서 끌 수 있어요.'

## 확인 간격 (`app/results/schedule.py`)
개찰 전 호출 없음. 개찰 결과 대기(waiting)는 개찰 뒤 7일까지 **5분**·그 뒤 3시간(2026-11-26, 운영 요청).
협상 공고(낙찰방법에 '협상')는 결과가 제안서평가 뒤에 나온다(개찰 뒤 중앙값 8일). 나라장터 웹 공고 상세에서
평가 일시를 읽어(`eval_at`, 하루 한 번 다시) 평가 전에는 부르지 않고 평가 시작부터 24시간 5분 → 3시간. 날짜가 없으면
(수요기관 평가·웹 실패) 30분. `docs/decisions/2026-11-27-proposal-eval-date.md`, 코드 `app/results/evaldate.py`.
낙찰 대기(opened)는 개찰 뒤 3시간 5분 → 24시간까지 30분 → 3시간. 개찰 60일 뒤 `expired`(메일 없음).
개찰이 7일 넘게 지났거나 개찰일이 없는 북마크는 감시를 만들지 않고 매 실행 다시 읽지도 않는다(SQL에서 거름).
정정공고로 차수·개찰일이 바뀌면(① 뒤라도) 다시 기다린다. 감시 행은 `ON CONFLICT DO NOTHING`(북마크·타이머 동시 생성).
알림 켠 북마크가 없는 감시는 부르지 않는다. 최근 개찰한 공고부터 보고, 개찰 결과를 받은 뒤에는 낙찰만 묻는다(1회).
한 실행은 G2B 확인 150초까지(유닛 240초 안에 발송까지). 순서: 지난 대기열 발송 → 본공고 찾기(④) → 감시 맞추기
→ 확인 → 대기열 → 발송.

## ④ 본공고 (2026-12-14, 설계 `docs/superpowers/specs/2026-12-14-prespec-notice-mail-design.md`)
본공고 `bfSpecRgstNo`(쉼표 목록 가능)에 사전규격 번호가 든 공고 중 가장 이른 것, 없으면 번호 빈 공고 중 같은 사업명·수요기관
(`by_title`, 메일에 확인 요청). 찾으면 `prespec_notice_links`(한 번만) + 사전규격 북마크한 사람마다 본공고 북마크(메모·알림
복사, 있으면 그대로) → 다음 단계에서 결과 감시. 메일은 stage `notice`(bid_id=사전규격), 받는 조건은 위와 같음.
근거 `docs/decisions/2026-12-14-prespec-to-notice-link.md`(번호 86%, 사업명 보조 약 3%).

## 데이터 (0013·0015·0017)
`bookmarks.notify_result`·`users.result_mail`(기본 true), `bid_result_watch`(공고별 단계 waiting·opened·final·expired,
final_kind awarded·failed, renotice_bid_id; 0015 `eval_at`·`eval_checked_at` 협상 공고 평가 일시), `bid_result_mails`(user·bid·stage UNIQUE).
0017 `prespec_notice_links`(사전규격마다 찾은 본공고·found_at·by_title), stage에 `notice`.

## API
- `PUT /bookmarks/{bid_id}` → 200 `{notify_result, watching, opening_at}`(전에는 204)
- `PATCH /bookmarks/{bid_id}` `{notify_result}` → 같은 모양. 내 북마크가 아니면 404
- `GET·PATCH /me`에 `result_mail`

## 화면
- 일반공고 북마크 직후 팝업 '결과가 나오면 메일로 알려드려요'(계정 스위치 켬일 때, '다시 보지 않기'는 이 브라우저
  `nara.resultMailNotice.hide`). 개찰일이 없으면 '개찰일 정보가 없어 결과 메일을 보내드릴 수 없어요.'
- 내 기록 > 북마크: 일반공고 카드마다 '결과 메일' 켜기/끄기. 설정 > 계정: '결과 메일 받기'(저장 실패 시 체크박스를 되돌림)

## 운영
`nara-result-watch.timer`(5분) → `python -m app.results`. 처음 한 번 `systemctl enable --now`(`docs/ops/RUNBOOK.md`).
G2B 몫 `G2B_RESULT_WATCH_DAILY_BUDGET`(3000, 낙찰정보서비스 — 낙찰 15,000 + 개찰 80,000과 합쳐 10만 아래). 결과 대기 공고 하나가 하루 288회(7일까지) → 동시에 10건 넘게 밀리면 그날 몫이 바닥나 최근 개찰 공고부터 본다.
