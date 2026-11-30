"""어시스턴트 루프와 b-ID 검증 (SPEC §8.6, §8.8-3, P3 게이트 '없는 b-ID 0건')."""

import json

from app.llm.assistant import FALLBACK_HINT, IdFilter, ToolOutcome, run_turn
from app.llm.base import TextDelta, ToolCall, ToolCalls
from app.llm.fake import FakeLLM, text_round, tool_round


def test_filter_removes_unknown_ids_across_chunk_boundaries():
    f = IdFilter(allowed={12, 3})
    out = "".join(f.feed(x) for x in ["찾은 공고: b1", "2와 b9", "99, [b3]", " 그리고 [b4", "4]."])
    out += f.flush()
    assert out == "찾은 공고: b12와 , [b3] 그리고 ."
    assert f.removed == ["b999", "b44"]


def test_filter_ignores_words_that_only_contain_b_digits():
    f = IdFilter(allowed=set())
    assert f.feed("web123 sub7 ") + f.flush() == "web123 sub7 "
    assert f.removed == []


class Tools:
    def __init__(self, ids=(5, 6)):
        self.ids = list(ids)
        self.calls: list[tuple[str, dict]] = []

    async def __call__(self, name, args):
        self.calls.append((name, args))
        if name == "navigate":
            return ToolOutcome(
                text='{"ok": true}',
                summary="navigate",
                action={"name": "open_tab", "params": {"tab": args["tab"]}},
            )
        items = [{"bid_id": f"b{i}", "title": f"공고 {i}"} for i in self.ids]
        return ToolOutcome(
            text=json.dumps({"items": items}, ensure_ascii=False),
            bid_ids=self.ids,
            summary=f"{name}: {len(items)}건",
        )


async def _turn(llm, tools, history=None, profile="AI 팀"):
    events: list[dict] = []
    result = await run_turn(
        llm,
        profile=profile,
        history=history or [],
        user_text="AI 공고 찾아줘",
        execute=tools,
        emit=events.append,
    )
    return result, events


def _tokens(events):
    return "".join(e["text"] for e in events if e["type"] == "token")


async def test_default_flow_calls_tool_then_answers_with_cards():
    llm, tools = FakeLLM(), Tools()
    result, events = await _turn(llm, tools)
    assert tools.calls[0][0] == "search_bids"
    assert _tokens(events) == "찾은 공고예요: b5, b6."
    assert result.card_ids == [5, 6] and result.warnings == []
    # 도구를 쓴 답은 금액을 맞춰 본 뒤 내보낸다: 검색 상태 → 확인 상태
    assert [e.get("stage") for e in events if e["type"] == "status"] == ["search", "explain"]


class BudgetTools(Tools):
    async def __call__(self, name, args):
        self.calls.append((name, args))
        item = {"bid_id": "b5", "title": "예찰 용역", "budget": "302,727,273원 (약 3억 272만 원)"}
        return ToolOutcome(text=json.dumps({"items": [item]}, ensure_ascii=False), bid_ids=[5])


async def test_search_answer_with_wrong_money_reading_is_rewritten():
    """2026-11-18 실측: 302,727,273원을 '약 30억 2700만원'으로 읽음 → 다시 쓰게 한다."""
    llm, tools = FakeLLM(), BudgetTools()
    llm.script_chat(
        tool_round("search_bids", {"keywords": ["예찰"]}),
        text_round("**예산:** 302,727,273원 (약 30 억 2700 만원)"),
        text_round("**예산:** 302,727,273원 (약 3억 272만 원)"),
    )
    result, events = await _turn(llm, tools)
    assert _tokens(events) == "**예산:** 302,727,273원 (약 3억 272만 원)"
    assert "30 억 2700 만" in result.warnings[0]
    retry = llm.payloads[-1][1][-1]["content"]
    assert "30 억 2700 만" in retry


async def test_search_answer_checks_money_only_and_allows_bounds_and_question_numbers():
    """검색 답은 금액만 본다: 건수·날짜, '10억 이상' 같은 구간, 질문에 나온 금액은 통과."""
    llm, tools = FakeLLM(), BudgetTools()
    answer = (
        "**고액 공고 (10억 이상):** 없음\n"
        "**5천만 원 미만:** 없음\n"
        "| 공고 | 예산 | 마감 |\n|---|---|---|\n| b5 | 3억 272만 원 | 2026-11-30 |\n"
        "1건 찾았어요. 질문하신 2억 원보다 커요."
    )
    llm.script_chat(tool_round("search_bids", {"keywords": ["예찰"]}), text_round(answer))
    events: list[dict] = []
    result = await run_turn(
        llm,
        profile="AI 팀",
        history=[],
        user_text="예산 2억 원 넘는 예찰 공고",
        execute=tools,
        emit=events.append,
    )
    assert _tokens(events) == answer and result.warnings == []


async def test_search_answer_drops_wrong_money_sentence_when_retry_fails():
    from app.llm.assistant import MONEY_HINT

    llm, tools = FakeLLM(), BudgetTools()
    bad = "예산은 약 30억 원이에요."
    llm.script_chat(
        tool_round("search_bids", {"keywords": ["예찰"]}),
        text_round(f"b5를 찾았어요. {bad}"),
        text_round(f"b5를 찾았어요. {bad}"),  # 다시 써도 틀리면 그 문장만 뺀다
    )
    _result, events = await _turn(llm, tools)
    assert _tokens(events) == f"b5를 찾았어요.\n\n{MONEY_HINT}"


async def test_hallucinated_id_never_reaches_user_or_cards():
    llm, tools = FakeLLM(), Tools()
    llm.script_chat(
        tool_round("search_bids", {"keywords": ["AI"]}),
        text_round("b5와 b777을 추천해요. 자세한 건 [b777]을 보세요.", size=2),
    )
    result, events = await _turn(llm, tools)
    assert "777" not in _tokens(events) and "777" not in result.content
    assert result.card_ids == [5]
    assert any("b777" in w for w in result.warnings)


async def test_ids_from_previous_turns_are_not_trusted():
    llm, tools = FakeLLM(), Tools()
    llm.script_chat(tool_round("search_bids", {"keywords": ["AI"]}), "b42와 b5를 보세요.")
    history = [
        {"role": "user", "content": "이전 질문"},
        {"role": "assistant", "content": "b42를 추천했어요."},
    ]
    result, events = await _turn(llm, tools, history=history)
    assert "b42" not in _tokens(events) and result.card_ids == [5]


async def test_repeated_identical_call_is_blocked():
    llm, tools = FakeLLM(), Tools()
    same = {"keywords": ["AI"], "limit": 5}
    llm.script_chat(
        tool_round("search_bids", same),
        tool_round("search_bids", same, call_id="call_2"),
        "b5예요.",
    )
    await _turn(llm, tools)
    assert len(tools.calls) == 1
    tool_msgs = [m for m in llm.payloads[-1][1] if m["role"] == "tool"]
    assert "반복" in tool_msgs[-1]["content"]


async def test_at_most_four_rounds_and_last_forces_no_tools():
    llm, tools = FakeLLM(), Tools()
    llm.script_chat(*(tool_round("search_bids", {"keywords": [f"k{i}"]}) for i in range(4)))
    await _turn(llm, tools)
    assert llm.calls["assistant"] == 4
    assert len(tools.calls) == 3
    assert [r["tool_choice"] for r in llm.requests] == ["auto", "auto", "auto", "none"]


async def test_unparsable_tool_call_falls_back_to_plain_answer_with_hint():
    llm, tools = FakeLLM(), Tools()
    llm.script_chat([ToolCalls([ToolCall("c1", "search_bids", "{broken")])], "일반 답변이에요.")
    result, events = await _turn(llm, tools)
    assert tools.calls == []
    assert llm.requests[-1]["tool_choice"] == "none"
    assert result.content.endswith(FALLBACK_HINT) and _tokens(events).endswith(FALLBACK_HINT)


async def test_unknown_tool_is_a_parse_failure():
    llm, tools = FakeLLM(), Tools()
    llm.script_chat([ToolCalls([ToolCall("c1", "delete_everything", "{}")])], "답변")
    result, _ = await _turn(llm, tools)
    assert tools.calls == [] and result.content.endswith(FALLBACK_HINT)


async def test_tool_results_are_fenced_and_inputs_are_bounded():
    llm, tools = FakeLLM(), Tools()
    history = [
        {"role": "user" if i % 2 == 0 else "assistant", "content": f"m{i}"} for i in range(30)
    ]
    await _turn(llm, tools, history=history, profile="가" * 900)
    first = llm.payloads[0][1]
    assert first[0]["role"] == "system" and "가" * 500 in first[0]["content"]
    assert "가" * 501 not in first[0]["content"]
    assert len(first) == 1 + 12 + 1  # 시스템 + 최근 12개 + 이번 질문
    tool_msg = next(m for m in llm.payloads[-1][1] if m["role"] == "tool")
    assert tool_msg["content"].startswith("<tool_result>")
    assert tool_msg["content"].endswith("</tool_result>")


async def test_navigate_emits_action_without_side_effects():
    llm, tools = FakeLLM(), Tools()
    llm.script_chat(tool_round("navigate", {"tab": "library"}), "내 기록으로 이동해요.")
    result, events = await _turn(llm, tools)
    assert result.actions == [{"name": "open_tab", "params": {"tab": "library"}}]


async def test_text_before_tool_call_is_streamed_and_kept():
    llm, tools = FakeLLM(), Tools()
    llm.script_chat(
        [TextDelta("찾아볼게요. "), *tool_round("search_bids", {"keywords": ["AI"]})], "b6이에요."
    )
    result, events = await _turn(llm, tools)
    assert _tokens(events) == "찾아볼게요. b6이에요." == result.content


def test_tool_registry_is_exactly_nine_read_only_tools():
    """§12.3·§15.8: 도구 목록에 쓰기 도구가 없다(읽기 전용 9개만).

    도구를 더하면 이 테스트를 고친다.
    """
    from app.llm.assistant import TOOL_NAMES, TOOLS

    assert TOOL_NAMES == {
        "search_bids",
        "get_bid",
        "analyze_bid",
        "recommend_bids",
        "list_bookmarks",
        "navigate",
        "search_companies",  # §15.8 낙찰·경쟁사 (P11)
        "get_company_awards",
        "compare_companies",
    }
    assert len(TOOLS) == 9
    writes = ("create", "update", "delete", "remove", "set_", "put_", "add_", "send", "save")
    for t in TOOLS:
        name = t["function"]["name"]
        assert not any(w in name for w in writes), name


# ---------- 낙찰·경쟁사 도구 답: 모아서 검증한 뒤 내보낸다 (§15.8, 2026-11-17 결정) ----------

COMPARE_RESULT = {"verdicts": [{"key": "amount_avg", "us": 1208634929, "them": 678086857}]}
GOOD = "평균은 우리 1,208,634,929원, 상대 678,086,857원이에요."
# 실제 모델 사례: 1,208,634,929원을 '12억 8,634만'으로 잘못 바꾸고 '두 배'처럼 새로 계산함
BAD = "평균은 12억 8,634만원이에요. 상대보다 두 배 가까이 많아요."


async def _company_turn(*answers: str):
    async def execute(name, args):
        return ToolOutcome(text=json.dumps(COMPARE_RESULT), summary=name)

    llm = FakeLLM()
    llm.script_chat(
        [TextDelta("비교해 볼게요. "), *tool_round("compare_companies", {"name": "경동"})],
        *answers,
    )
    result, events = await _turn(llm, execute)
    return llm, result, events


async def test_company_answer_is_held_then_sent_when_numbers_match():
    llm, result, events = await _company_turn(GOOD)
    from app.llm.assistant import CHECK_STATUS

    # 도구 전 문장은 바로 나가고, 도구 뒤 답은 검증 상태를 알린 뒤 한 번에 나간다
    tokens = [e["text"] for e in events if e["type"] == "token"]
    assert tokens == ["비교해 볼게요. ", GOOD]
    assert any(e.get("message") == CHECK_STATUS for e in events)
    assert result.content == "비교해 볼게요. " + GOOD and result.warnings == []
    assert llm.calls["assistant"] == 2


async def test_wrong_numbers_never_reach_user_and_retry_quotes_the_line():
    llm, result, events = await _company_turn(BAD, GOOD)
    text = _tokens(events)
    assert "12억" not in text and "두 배" not in text
    assert text == "비교해 볼게요. " + GOOD == result.content
    retry = llm.payloads[-1][1][-1]
    assert retry["role"] == "user" and "12억 8,634만원" in retry["content"]
    assert llm.requests[-1]["tool_choice"] == "none"
    assert len(result.warnings) == 1 and "12억 8,634만" in result.warnings[0]


async def test_still_wrong_after_retry_drops_only_bad_sentences():
    from app.llm.assistant import NUMBER_HINT

    llm, result, events = await _company_turn(BAD, f"{GOOD} 상대보다 1.8배예요.\n- 차이 5억")
    text = _tokens(events)
    assert text == f"비교해 볼게요. {GOOD}\n\n{NUMBER_HINT}"
    assert "1.8배" not in text and "5억" not in text
    assert "문장 2개 뺌" in result.warnings[-1]


async def test_nothing_left_after_retry_gives_fixed_notice():
    from app.llm.assistant import NUMBER_FAILED

    _, result, events = await _company_turn(BAD, BAD)
    assert _tokens(events) == "비교해 볼게요. " + NUMBER_FAILED


async def test_retry_that_only_writes_a_tool_call_falls_back_to_trimmed_first_answer():
    # 실제 모델(2026-11-17): 다시 만들라고 하자 tool_choice='none'인데 도구 호출을 글로 씀
    from app.llm.assistant import NUMBER_HINT

    tool_text = "<tool_call>\n<function=compare_companies>\n<parameter=name>\n경동\n</parameter>"
    first = f"{GOOD} 상대보다 두 배 가까이 많아요."
    _, result, events = await _company_turn(first, tool_text)
    text = _tokens(events)
    assert "tool_call" not in text and "두 배" not in text
    assert text == f"비교해 볼게요. {GOOD}\n\n{NUMBER_HINT}"


async def test_company_answer_spacing_before_units_is_tidied():
    _, result, events = await _company_turn("평균 1,208,634,929 원, 상대 678,086,857 원이에요.")
    assert _tokens(events).endswith("평균 1,208,634,929원, 상대 678,086,857원이에요.")
    assert result.warnings == []


async def test_foreign_chars_never_reach_user():
    """2026-11-25 운영: '充分的한 준비'. 입력에 없던 한자·가나는 스트림에서 지운다."""
    llm = FakeLLM()
    llm.script_chat(text_round("입찰에는 充分的한 준비가 필요해요.", size=2))
    result, events = await _turn(llm, Tools())
    assert _tokens(events) == "입찰에는 한 준비가 필요해요."
    assert "充" not in result.content
