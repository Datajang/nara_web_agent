"""LLM 출력에 섞인 중국어·일본어 글자 (2026-11-30 운영: 요약 '협상 결과에 따라另行 결정',
어시스턴트 '充分的한 준비'). 입력(원문·도구 결과)에 있던 한자는 그대로 둔다."""

from app.llm.lang import allowed_chars, foreign, strip_foreign


def test_finds_han_and_kana_not_in_input():
    assert foreign("협상 결과에 따라另行 결정", frozenset()) == ["另", "行"]
    assert foreign("テスト 결과", frozenset()) == ["テ", "ス", "ト"]
    assert foreign("한국어만 · 2026년 「공고」", frozenset()) == []


def test_korean_middle_dot_is_not_foreign():
    """공고문에 자주 쓰는 가운뎃점(U+30FB)은 가타카나 블록이지만 문장부호다."""
    assert foreign("설계・구축", frozenset()) == []


def test_hanja_from_input_is_allowed():
    msgs = [
        {"role": "system", "content": "규칙"},
        {"role": "user", "content": "<file>株式會社 한빛 납품</file>"},
        {"role": "tool", "content": None},
    ]
    ok = allowed_chars(msgs)
    assert foreign("株式會社 한빛이 수행", ok) == []
    assert foreign("株式會社 另行", ok) == ["另", "行"]


def test_strip_removes_only_foreign():
    assert strip_foreign("따라另行 결정, 株式會社", frozenset("株式會社")) == "따라 결정, 株式會社"
