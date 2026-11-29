"""Auto-add policy: the Task A gate plus the two rules learned in exp-004."""

from __future__ import annotations

import pytest

from assistant.dedupe import event_key, find_match
from assistant.policy import Verified, decide, identity_ok, literal_match

OFFICIAL = "https://acme.example/news/keynote"
BLOG = "https://blog.example/acme"
OTHER = "https://other.example/acme"
DOMAINS = ["acme.example"]
TODAY = "2026-11-24"


def _v(**kw) -> Verified:
    base = dict(verdict="supported", abstain=False, event_start="2026-12-10 03:00", correction=None,
                distortion_type="none", cited=[OFFICIAL], observed=[OFFICIAL],
                texts={OFFICIAL: "Acme Orbit keynote streams December 9, 2026 at 10 a.m. PST."},
                docs={OFFICIAL: {"title": "Acme Orbit keynote"}},
                meta={OFFICIAL: {"provenance_group": "auto-1", "derivative": False}})
    base.update(kw)
    return Verified(**base)


def _decide(v, **kw):
    args = dict(name="Acme Orbit Keynote", claimed_start="2026-12-10 03:00", local_tz=None,
                official_domains=DOMAINS, today=TODAY)
    args.update(kw)
    return decide(v, **args)


def test_official_source_with_the_time_is_added():
    d = _decide(_v())
    assert d.status == "auto_added" and d.reasons == [] and d.official_url == OFFICIAL
    assert any(e["quote"] and "december 9" in e["quote"] for e in d.evidence)


def test_time_only_in_a_snippet_goes_to_approval():
    """exp-004 RW10: the cited page was read but did not contain the time."""
    body = "Acme Orbit keynote is coming on December 9, 2026. " + "More details about sessions. " * 60
    d = _decide(_v(texts={OFFICIAL: body}))
    assert d.status == "pending_approval" and "TIME_NOT_IN_CITED_TEXT" in d.reasons
    # The same official page read back almost empty (JS-rendered) is reported as unreadable.
    thin = _decide(_v(texts={OFFICIAL: "Acme Orbit. Buy now."}))
    assert "OFFICIAL_UNREADABLE" in thin.reasons


def test_unread_citation_is_blocked_by_the_gate():
    d = _decide(_v(observed=[]))
    assert d.status == "pending_approval" and "GATE_BLOCKED" in d.reasons


def test_a_different_event_is_not_added():
    """exp-004 RW11: the correction pointed at another event of the same company."""
    v = _v(texts={OFFICIAL: "Acme Home event streams December 9, 2026 at 10 a.m. PST."},
           docs={OFFICIAL: {"title": "Acme Home event"}})
    d = _decide(v, name="Acme Orbit Keynote")
    assert d.status == "pending_approval" and "IDENTITY_MISMATCH" in d.reasons


def test_a_correction_that_moves_the_date_far_needs_review():
    v = _v(verdict="refuted", correction="한국시간 2026-12-10 03:00", distortion_type="timezone_or_date_error")
    d = _decide(v, claimed_start="2026-12-20 03:00")
    assert "LARGE_DATE_CHANGE" in d.reasons


def test_timezone_correction_is_added_when_written_in_the_correction():
    v = _v(verdict="refuted", correction="한국시간 2026-12-10 03:00", distortion_type="timezone_or_date_error")
    assert _decide(v, claimed_start="2026-12-09 10:00").status == "auto_added"
    # Without the corrected HH:MM in the correction the gate refuses it.
    bad = _v(verdict="refuted", correction="한국시간 새벽", distortion_type="timezone_or_date_error")
    assert "GATE_BLOCKED" in _decide(bad, claimed_start="2026-12-09 10:00").reasons


def test_two_copies_of_one_article_are_one_source():
    text = "Acme Orbit keynote streams December 9, 2026 at 10 a.m. PST. " * 3
    v = _v(cited=[BLOG, OTHER], observed=[BLOG, OTHER], texts={BLOG: text, OTHER: text},
           docs={BLOG: {"title": "Acme Orbit"}, OTHER: {"title": "Acme Orbit"}},
           meta={BLOG: {"provenance_group": "auto-1"}, OTHER: {"provenance_group": "auto-1"}})
    d = _decide(v)
    assert d.status == "pending_approval" and "GATE_BLOCKED" in d.reasons


def test_two_independent_sources_pass_but_are_marked():
    t1 = "Acme Orbit keynote streams December 9, 2026 at 10 a.m. PST."
    t2 = "아크미 오르빗 키노트(Acme Orbit)는 한국시간 12월 10일 오전 3시에 시작한다."
    v = _v(cited=[BLOG, OTHER], observed=[BLOG, OTHER], texts={BLOG: t1, OTHER: t2},
           docs={BLOG: {"title": "Acme Orbit"}, OTHER: {"title": "Acme Orbit"}},
           meta={BLOG: {"provenance_group": "auto-1"}, OTHER: {"provenance_group": "auto-2"}})
    d = _decide(v)
    assert d.status == "auto_added" and d.reasons == ["NO_OFFICIAL_SOURCE"]


def test_not_enough_evidence_is_tracked_until_the_date_passes():
    v = _v(verdict="not_enough_evidence", abstain=True, event_start=None)
    assert _decide(v).status == "tracking"
    assert _decide(v, claimed_start="2026-11-01").status == "rejected"


def test_refuted_without_correction_is_dropped():
    assert _decide(_v(verdict="refuted", correction=None)).status == "rejected"


def test_date_only_release_needs_only_the_date():
    v = _v(event_start="2027-02-26", texts={OFFICIAL: "Acme Orbit launches February 26, 2027."})
    assert _decide(v, claimed_start="2027-02-26").status == "auto_added"


def test_conflicting_entry_goes_to_approval():
    assert "CONFLICT" in _decide(_v(), conflict=True).reasons


@pytest.mark.parametrize("text, start, zone, ok", [
    ("Streams June 8, 2026 at 10 a.m. PDT", "2026-06-09 02:00", None, True),
    ("Streams June 8, 2026 at 10:00 AM PDT", "2026-06-09 02:00", None, True),
    ("한국시간 6월 9일 오전 2시 시작", "2026-06-09 02:00", None, True),
    ("2026년 6월 9일 02:00 KST", "2026-06-09 02:00", None, True),
    ("Le 9 septembre 2026, 16h CEST", "2026-09-09 23:00", None, False),   # French month: not handled
    ("9 September 2026 at 4 p.m. CEST", "2026-09-09 23:00", None, True),
    ("Streams June 8, 2026", "2026-06-09 02:00", None, False),            # date without time
    ("Streams June 8, 2026 at 11 a.m. PDT", "2026-06-09 02:00", None, False),
    ("Out February 26, 2027", "2027-02-26", None, True),
])
def test_literal_match(text, start, zone, ok):
    assert bool(literal_match(text, start, zone)) is ok


def test_identity_needs_most_name_words():
    assert identity_ok("Nintendo Direct", "Nintendo Direct airs Sept 9")
    assert not identity_ok("Apple Mac event", "Apple Welcome home smart home event")


def test_event_key_keeps_years_apart_and_matches_similar_names():
    assert event_key("tech", "WWDC 2021", "2021-06-08") != event_key("tech", "WWDC 2026", "2026-06-08")
    existing = [{"event_key": event_key("game", "Nintendo Direct", "2026-09-09"), "interest": "game",
                 "title": "Nintendo Direct", "start_kst": "2026-09-09 23:00"}]
    assert find_match(existing, "game", "Nintendo Direct Showcase", "2026-09-10") is not None
    assert find_match(existing, "game", "Nintendo Direct", "2026-12-01") is None


def test_event_name_domain_and_press_wires_count_as_official():
    from assistant.policy import is_official
    assert is_official("https://aws.amazon.com/events/reinvent", [], ["AWS re:Invent 2026"])
    assert not is_official("https://www.nintendolife.com/news", [], ["Nintendo Direct"])
    assert is_official("https://www.prnewswire.com/news-releases/x.html", [], ["HONOR Magic9"])
    assert not is_official("https://www.beri.net/events/aws-reinvent-2026", [], ["AWS re:Invent"])


def test_press_release_date_only_event_is_added():
    """Live run 2: a launch date in the company's own wire release."""
    url = "https://www.prnewswire.com/news-releases/honor-magic9.html"
    v = _v(event_start="2026-12-21", cited=[url], observed=[url],
           texts={url: "HONOR has announced December 21 as the date for the HONOR Magic9 Pro Max launch."},
           docs={url: {"title": "HONOR Magic9 Pro Max launch event"}}, meta={url: {}})
    d = _decide(v, name=["HONOR Magic9 Pro Max launch event"], claimed_start="2026-12-21")
    assert d.status == "auto_added" and d.official_url == url


def test_invented_time_becomes_an_all_day_entry():
    """Live run 3: the release gave only the date; the model added 05:00 on its own."""
    url = "https://www.prnewswire.com/news-releases/honor-magic9.html"
    v = _v(event_start="2026-12-21 05:00", cited=[url], observed=[url],
           texts={url: "HONOR has announced December 21 as the date for the HONOR Magic9 Pro Max launch."},
           docs={url: {"title": "HONOR Magic9 Pro Max launch event"}}, meta={url: {}})
    d = _decide(v, name=["HONOR Magic9 Pro Max launch event"], claimed_start="2026-12-21")
    assert d.status == "auto_added" and d.event_start == "2026-12-21"
    assert d.reasons == ["TIME_UNCONFIRMED"] and any(e["quote"] for e in d.evidence)
    # A refuted claim keeps the strict rule: its corrected time must be written somewhere.
    r = _v(verdict="refuted", correction="2026-12-21 05:00", distortion_type="timezone_or_date_error",
           event_start="2026-12-21 05:00", cited=[url], observed=[url], texts=v.texts, docs=v.docs, meta={url: {}})
    assert "TIME_NOT_IN_CITED_TEXT" in _decide(r, name=["HONOR Magic9"], claimed_start="2026-12-21").reasons


def test_a_timezone_conversion_is_not_a_refutation():
    """Live run 4: "8 p.m. EST" was called refuted although the KST time matched."""
    v = _v(verdict="refuted", correction="한국시간 2026-12-10 03:00", distortion_type="timezone_or_date_error")
    d = _decide(v, claimed_start="2026-12-10 03:00")
    assert d.status == "auto_added" and "CLAIM_WAS_RIGHT" in d.reasons


def test_refuted_without_an_official_date_is_tracked():
    """Live run 5: 'December 2' was wrong, but the maker only says 'targeting 2026'."""
    v = _v(verdict="refuted", correction="공식 발표는 '2026년 출시 목표'뿐", event_start=None,
           distortion_type="forecast_as_fact")
    d = _decide(v, claimed_start="2026-12-02")
    assert d.status == "tracking" and d.reasons == ["OFFICIAL_DATE_UNKNOWN"]


def test_korean_public_hosts_count_as_official_for_jobs_and_hackathons():
    from assistant.config import DEFAULT_INTERESTS
    from assistant.policy import is_official
    domains = {i["id"]: i["official_domains"] for i in DEFAULT_INTERESTS}
    assert is_official("https://mediahub.seoul.go.kr/archives/2020094", domains["hackathon"])
    assert is_official("https://www.scnu.ac.kr/scnuai/na/ntt/selectNttInfo.do", domains["hackathon"])
    assert is_official("https://www.moel.go.kr/news/notice/noticeView.do", domains["jobs"])
    assert not is_official("https://ulsanstartuphub.kr/program", domains["hackathon"])
    assert not is_official("https://blog.naver.com/x/1", domains["jobs"])
    assert not is_official("https://www.seoul.go.kr.example.com/x", domains["jobs"])


def test_a_verified_event_that_already_happened_is_not_added():
    """Live calendar run 2026-11-29: a job fair of 11-25 was auto-added on 11-29."""
    d = _decide(_v(), today="2026-12-11")
    assert d.status == "rejected" and d.reasons == ["PAST"]
    assert _decide(_v(), today="2026-12-10").status == "auto_added"   # the same day still counts


def test_the_same_exam_named_two_ways_is_one_event():
    """Live calendar run 2026-11-29: one written exam was added twice under two names."""
    existing = [{"event_key": event_key("jobs", "한국동서발전 상반기 신입사원 채용 필기시험", "2026-12-19"),
                 "interest": "jobs", "title": "한국동서발전 2027 상반기 신입 필기시험", "start_kst": "2026-12-19"}]
    assert find_match(existing, "jobs", "한국동서발전 2027년 상반기 신입 필기시험", "2026-12-19") is not None
    assert find_match(existing, "jobs", "한국전력 2027 상반기 신입 필기시험", "2026-12-19") is None
