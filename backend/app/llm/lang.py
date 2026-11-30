"""LLM 출력에 섞인 중국어·일본어 글자 (2026-11-30).

Qwen3.5-9B가 한국어 문장 중간에 중국어를 섞는 일이 있다(운영: 요약 '협상 결과에 따라另行 결정',
어시스턴트 '充分的한 준비'). 입력(공고 원문·도구 결과·질문)에 있던 한자는 원문 표기라 그대로 두고,
그 밖의 한자·가나만 '한국어 아님'으로 본다. 구조화 출력은 한 번 다시 쓰게 한 뒤 지우고(structured),
어시스턴트 스트림은 바로 지운다(assistant).
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

# 히라가나·가타카나(가운뎃점 U+30FB 제외 — 공고문의 문장부호)·한자(확장 A·통합·호환)
_FOREIGN = re.compile(r"[぀-ゟ゠-ヺー-ヿ㐀-䶿一-鿿豈-﫿]")


def _texts(messages: Iterable[dict[str, Any]]) -> Iterable[str]:
    for m in messages:
        content = m.get("content")
        if isinstance(content, str):
            yield content


def allowed_chars(messages: Iterable[dict[str, Any]]) -> frozenset[str]:
    """입력 메시지에 나온 한자·가나(원문 표기라 출력에 있어도 된다)."""
    return frozenset(ch for text in _texts(messages) for ch in _FOREIGN.findall(text))


def foreign(text: str, allowed: frozenset[str]) -> list[str]:
    """입력에 없던 한자·가나(나온 순서, 중복 없이)."""
    return list(dict.fromkeys(ch for ch in _FOREIGN.findall(text) if ch not in allowed))


def strip_foreign(text: str, allowed: frozenset[str]) -> str:
    return _FOREIGN.sub(lambda m: m.group() if m.group() in allowed else "", text)
