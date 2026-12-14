# 운영 피드백 진행 (2) — rc27부터

앞 기록은 `docs/PROGRESS_ops_feedback.md`(rc26까지, '나중에 할 업데이트' 목록도 거기).

## 2026-12-14
- 버그(사용자 보고): 검색 기간 직접 선택이 90일 넘으면 422 → '검색하지 못했어요'. 직접 선택은 상한
  없앰(프리셋·어시스턴트는 90일). 거꾸로면 요청 전에 날짜 옆에 이유. 빈 구간 보충은 그대로 검색당 31일·40회.
- 요청: 개인 프로필 분석도 팀에 자동 공유(현재 팀원 기준, 나가면 빠짐). `history/repo.py` `_team_link`, SPEC P6.
- 요청: 북마크한 사전규격의 본공고가 올라오면 메일 + 본공고 자동 북마크(결과 메일 이어 받음). 5분 타이머가 DB만 봄,
  번호 → 없으면 같은 사업명·수요기관. 0017. 설계 `docs/superpowers/specs/2026-12-14-prespec-notice-mail-design.md`,
  확인 `docs/decisions/2026-12-14-prespec-to-notice-link.md`, 요약 `docs/RESULT_MAIL.md` ④.
- 로컬 Node 22.14는 프론트 테스트(jsdom→undici 8, Node 22.18+ 필요)가 안 돈다. 검사는 스크래치의 Node 22.24로 돌림.
