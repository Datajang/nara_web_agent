"""PROMPT_VERSION (SPEC §4·§8.1-5). 모델 접미사를 붙여, 모델이나 프롬프트가 바뀌면 캐시가 자연히
분리된다 (예: v1+q35-9b). 프롬프트(llm/prompts/*.md)를 고치면 해당 값을 올린다.
"""

# v11: 모든 시스템 프롬프트 끝에 한국어 규칙(LANG_RULE) — 운영 요약에 중국어 '另行' (2026-11-30)
# v10: 분석 결과 개편 — 사업 이해·필요한 것·프로필 보완, 요약 scope는 서버가 합침 (2026-11-16)
# v9: 분석 적합도 점수 기준표·temperature 0 (2026-11-14)
# v8: 근거 파일명은 서버가(map 청크 파일·evidence 위치), 모델이 베낀 서버 경고 제거 (2026-11-13)
# v7: 첨부 선택(공고서 대체·한 문서 한 형식), 근거 파일명 확인, 첨부 경고는 서버가 (2026-11-13)
# v6: 평가 방식 보기 (2026-11-13)
# v5: G2B 공고 정보 메타·원문 대조·계약 방식 보기, v4: 일정 날짜 형식 (2026-11-13)
# v3: 출력 길이 상한(CAPS), v2: 모든 필드 required (2026-11-12)
PROMPT_VERSION = "v11"
SUMMARY_PROMPT = PROMPT_VERSION
ANALYSIS_PROMPT = PROMPT_VERSION
SCORE_PROMPT = PROMPT_VERSION


def prompt_version(base: str, model_id: str) -> str:
    return f"{base}+{model_id}"


def bid_ref(bid_id: int) -> str:
    """LLM과 API에는 URL·경로 대신 짧은 ID만 준다 (규칙 6)."""
    return f"b{bid_id}"


def parse_bid_ref(ref: object) -> int | None:
    s = str(ref).strip()
    return int(s[1:]) if s.startswith("b") and s[1:].isdigit() and len(s) < 19 else None
