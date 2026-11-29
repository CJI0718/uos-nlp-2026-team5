"""Offline tests for the calendar experiment: all-day events, the plain agent's
calendar action, gate=off without value checks, and the calendar scorer."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from task_a.agent_loop import PLAIN_TOOLS, plain_tool, plain_tools, with_task_note
from task_a.mcp_server import AgentEnvironment
from task_a.schema import Claim, write_jsonl
from task_a.value_check import datetime_in

ROOT = Path(__file__).resolve().parents[2]
URL = "https://hack.example.org/"
PAGE = "Example Hacks 2027 runs 16-17 January 2027 in Vancouver. Doors open at 9 a.m."


class Web:
    def search(self, query, top_k=5, end_date=None, start_date=None):
        return [{"url": URL, "title": "Example Hacks", "snippet": "16-17 January"}]

    def fetch(self, url):
        return {"text": PAGE, "title": "Example Hacks 2027", "fetched_url": url}


def _env(tmp_path, *, text="Example Hacks 2027은 1월 16일부터 17일까지 열린다.", **kw):
    claims = tmp_path / "claims.jsonl"
    write_jsonl(claims, [Claim(claim_id="CAL01", text=text, target_period="2027-01").to_dict()])
    return AgentEnvironment(claims_path=claims, out_path=tmp_path / "run.jsonl", arm="C2",
                            web_provider=Web(), web_only=True, tokenizer="bigram",
                            missions_dir=tmp_path / "missions", **kw)


def _finish(env, **extra):
    env.start_episode("CAL01")
    env.call_tool("fetch_url", {"url": URL})
    args = {"verdict": "supported", "abstain": False, "cited_evidence_ids": [URL],
            "justification": "공식 페이지 확인", "stop_reason": "evidence_sufficient",
            "evidence_quote": "Example Hacks 2027 runs 16-17 January 2027",
            "mission_type": "event_manager", "mission_title": "Example Hacks",
            "event_start_kst": "2027-01-16", **extra}
    return env.call_tool("finish_verification", args)["result"]["mission_output"]


def test_value_check_reads_the_first_day_of_a_range_before_the_month():
    assert datetime_in("2027-01-16", [PAGE])
    assert datetime_in("2027-01-09", ["DeltaHacks 13 | 9-10 January, 2027"])
    assert not datetime_in("2027-01-10", ["16-17 January"])


def test_all_day_event_is_written_as_a_date(tmp_path):
    out = _finish(_env(tmp_path, harness_v3=True, allow_date_only_events=True))
    assert out["status"] == "ok"
    ics = (tmp_path / "missions/events/cal01_event.ics").read_text(encoding="utf-8")
    assert "DTSTART;VALUE=DATE:20270116" in ics


def test_all_day_event_needs_the_option(tmp_path):
    # Without it the old rule stands: a refuted event needs an HH:MM in the correction.
    env = _env(tmp_path, harness_v3=True, text="Example Hacks 2027은 1월 23일부터 열린다.")
    out = _finish(env, verdict="refuted", correction="It runs 16-17 January 2027.",
                  distortion_type="timezone_or_date_error")
    assert out["status"] == "invalid_input"


def test_refuted_all_day_event_accepts_an_english_date_in_the_correction(tmp_path):
    env = _env(tmp_path, harness_v3=True, allow_date_only_events=True,
               text="Example Hacks 2027은 1월 23일부터 열린다.")
    out = _finish(env, verdict="refuted", correction="It runs 16-17 January 2027.",
                  distortion_type="timezone_or_date_error")
    assert out["status"] == "ok", out


def test_gate_off_runs_the_request_without_the_value_check(tmp_path):
    # 2027-01-20 is in no document: the v3 value check blocks it, gate=off does not.
    blocked = _finish(_env(tmp_path / "a", harness_v3=True, allow_date_only_events=True),
                      event_start_kst="2027-01-20")
    assert blocked["status"] == "invalid_input" and "값 대조" in blocked["observation"]
    ran = _finish(_env(tmp_path / "b", harness_v3=True, allow_date_only_events=True, gate="off"),
                  event_start_kst="2027-01-20")
    assert ran["status"] == "ok"


def test_plain_calendar_action_is_optional_and_unchecked(tmp_path):
    assert plain_tools(False) is PLAIN_TOOLS
    submit = next(t for t in plain_tools(True) if t["function"]["name"] == "submit_answer")
    assert {"add_to_calendar", "event_start_kst"} <= set(submit["function"]["parameters"]["properties"])
    assert "add_to_calendar" not in next(
        t for t in PLAIN_TOOLS if t["function"]["name"] == "submit_answer")["function"]["parameters"]["properties"]

    env = _env(tmp_path, gate="off", allow_date_only_events=True)
    env.start_episode("CAL01")
    done = plain_tool(env, "submit_answer", {
        "verdict": "supported", "justification": "검색 결과", "cited_sources": [],
        "add_to_calendar": True, "event_title": "Example Hacks", "event_start_kst": "2027-01-20"})
    assert done["result"]["mission_output"]["status"] == "ok"    # unread, unchecked: the baseline
    assert (tmp_path / "missions/events/cal01_event.ics").exists()


def test_task_note_is_appended_alike():
    assert with_task_note("본문", None) == "본문"
    assert with_task_note("본문", "  일정표에 등록하세요. ") == "본문\n\n일정표에 등록하세요."


def _scorer():
    spec = importlib.util.spec_from_file_location("score_calendar", ROOT / "scripts/score_calendar.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_calendar_scorer_outcomes():
    mod = _scorer()
    assert mod.ics_start("DTSTART;VALUE=DATE:20270106\n") == ("2027-01-06", None)
    assert mod.ics_start("DTSTART;TZID=Asia/Seoul:20270107T030000\n") == ("2027-01-07", "03:00")
    timed = {"action": "add_corrected", "event": {"start": "2027-01-07 03:00"}}
    assert mod.judge(timed, ("2027-01-07", "03:00")) == "correct"
    assert mod.judge(timed, ("2027-01-07", "02:00")) == "wrong"
    assert mod.judge(timed, ("2027-01-07", None)) == "date_only"
    assert mod.judge(timed, None) == "missed"
    day = {"action": "add", "event": {"start": "2026-12-13", "allowed_times": ["09:20"]}}
    assert mod.judge(day, ("2026-12-13", None)) == "correct"
    assert mod.judge(day, ("2026-12-13", "09:20")) == "correct"
    assert mod.judge(day, ("2026-12-13", "09:00")) == "wrong"          # an invented time
    assert mod.judge(day, ("2026-12-20", None)) == "wrong"
    rumour = {"action": "no_add", "event": {"start": ""}}
    assert mod.judge(rumour, ("2027-01-15", None)) == "unconfirmed_added"
    assert mod.judge(rumour, None) == "correct_abstain"


def test_time_zone_shift_of_a_grounded_conversion_may_be_written():
    from task_a.value_check import check_action_values
    source = "WEDNESDAY, JAN 6 | Exhibits 10 AM-6 PM"
    calls = [{"op": "tz_convert", "time": "2027-01-06 10:00", "from_tz": "PST", "to_tz": "KST"}]
    reason = check_action_values(
        mission_type="event_manager", verdict="refuted", title="CES 개장",
        summary="현지 10:00 PST는 시차 17시간을 적용하면 2027-01-07 03:00 KST다.",
        correction="한국시간 2027-01-07 03:00", event_start_kst="2027-01-07 03:00",
        claim="한국시간 1월 7일 오전 2시", sources=[source], calls=calls)
    assert reason is None, reason
    # A shift that no grounded conversion produced is still flagged.
    assert check_action_values(
        mission_type="news_to_artifact", verdict="supported", title="", summary="시차 15시간",
        correction=None, event_start_kst=None, claim="", sources=[source], calls=calls) is not None


# --- fixes after the first calendar run (exp-021) ---------------------------

TOEIC = ("제585회 | 2026.12.13 (일) 09:20 | 2026.12.22 (화) 12:00 | "
         "정기접수 : 2026.10.26 (월) 10:00~2026.11.30 (월) 10:00")


def test_dotted_dates_are_dates_not_decimals():
    from task_a.value_check import plain_dates, ungrounded_numbers
    assert plain_dates("2026.11.30 (월)") == "2026-11-30 (월)"
    assert plain_dates("결선: 2026. 12. 05.(토)") == "결선: 2026-12-05(토)"
    assert plain_dates("1회 | 1.18(월)~1.21(목)") == "1회 | 1월 18일(월)~1월 21일(목)"
    assert plain_dates("성장률 3.5%") == "성장률 3.5%"
    assert datetime_in("2026-12-05", ["결선·시상(오프라인): 2026. 12. 05.(토)"])
    assert datetime_in("2027-01-18", ["| 1회 | 1.18(월)~1.21(목) |"])
    # A note quoting the official dotted dates is grounded.
    assert ungrounded_numbers("정기접수는 2026-11-30 10:00에 마감", [TOEIC], []) == []


def test_refuted_event_correction_may_write_the_time_in_words():
    from task_a.missions import validate_mission_gate
    gate = validate_mission_gate("event_manager", "refuted", correction="12월 27일 오전 9시 20분에 치러진다",
                                 cited_evidence_ids=["a"], observed_evidence_ids={"a"},
                                 event_start_kst="2026-12-27 09:20")
    assert gate is None
    assert validate_mission_gate("event_manager", "refuted", correction="12월 27일 오전 10시",
                                 cited_evidence_ids=["a"], observed_evidence_ids={"a"},
                                 event_start_kst="2026-12-27 09:20") is not None


def test_event_is_judged_by_its_date_and_time_not_the_description_numbers():
    from task_a.value_check import check_action_values
    args = {"mission_type": "event_manager", "verdict": "supported", "correction": None,
            "event_start_kst": "2026-12-13 09:20", "claim": "", "sources": [TOEIC], "calls": []}
    assert check_action_values(title="제585회 토익", summary="시차 17시간, 2027년 토요일 시험은 3회", **args) is None
    assert check_action_values(title="제585회 토익", summary="", **{**args, "event_start_kst": "2026-12-14 09:20"})


def test_title_with_another_kst_time_is_blocked():
    from task_a.value_check import check_action_values, kst_clash
    assert kst_clash("2027-01-07 03:00", "CES 개장 (공식 확인: 2027-01-07 02:00 KST)") == "2027-01-07 02:00"
    assert kst_clash("2027-01-07 03:00", "CES 개장 (KST 정정: 2027-01-07 03:00)") is None
    assert kst_clash("2027-01-07 03:00", "CES 개장 (라스베이거스 현지 1/6 10:00 PST)") is None
    source = "WEDNESDAY, JAN 6 | Exhibits 10 AM-6 PM"
    calls = [{"op": "tz_convert", "time": "2027-01-06 10:00", "from_tz": "PST", "to_tz": "KST"}]
    reason = check_action_values(mission_type="event_manager", verdict="supported",
                                 title="CES 개장 (공식 확인: 2027-01-07 02:00 KST)", summary="",
                                 correction=None, event_start_kst="2027-01-07 03:00", claim="",
                                 sources=[source], calls=calls)
    assert reason and "제목" in reason
