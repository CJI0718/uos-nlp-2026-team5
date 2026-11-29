"""Settings (interests, budget, schedule, model) kept as one JSON file.

Secrets never live here: API keys come from the environment or an allow-listed
.env loader, and only their presence is reported.
"""

from __future__ import annotations

import copy
import json
import os
import re
from pathlib import Path

from task_a.web import load_env_file

#: Keys the app may take from a .env file. Nothing else is imported.
SECRET_KEYS = ("MISTRAL_API_KEY", "TAVILY_API_KEY")

#: The first interest set (2026-11-24). The fictional demo data is built on it.
TECH_GAME_INTERESTS = [
    {
        "id": "tech",
        "name": "테크 행사·신제품 발표",
        "enabled": True,
        # {month} {next_month} {year} {next_year} are filled in at run time,
        # so searches look for upcoming events rather than last season's.
        "queries": [
            "tech event keynote {month} {year} date time announced",
            "product launch event {next_month} {year} date announced",
            "CES {next_year} keynote schedule date time",
            "Galaxy Unpacked {next_year} date announced",
        ],
        "keywords": [],
        "official_domains": ["apple.com", "samsung.com", "google.com", "blog.google",
                             "microsoft.com", "ces.tech"],
    },
    {
        "id": "game",
        "name": "게임 쇼케이스·출시일",
        "enabled": True,
        "queries": [
            "game showcase {month} {year} date time announced",
            "Nintendo Direct {month} {year}",
            "The Game Awards {year} date time",
            "game release date {next_month} {year} officially announced",
        ],
        "keywords": [],
        "official_domains": ["nintendo.com", "nintendo.co.kr", "playstation.com", "xbox.com",
                             "rockstargames.com", "ea.com", "ubisoft.com", "thegameawards.com"],
    },
]

#: The user's interests for the live assistant (2026-11-29): jobs, hackathons, new devices.
#: Official domains are where the app accepts an announcement as the primary source.
DEFAULT_INTERESTS = [
    {
        "id": "jobs",
        "name": "취업·자격시험",
        "enabled": True,
        # Aimed at the next two months: announcements for them are what a calendar needs now.
        "queries": [
            "토익 정기시험 일정 {next_month_year}년 {next_month_ko} 접수 마감",
            "{next_year}년 국가기술자격 시험일정 1회 원서접수",
            "{next_month_year}년 {next_month_ko} 공채 서류 마감 채용 일정",
            "토익스피킹 {month_after_year}년 {month_after_ko} 시험 일정",
            "{next_month_year}년 {next_month_ko} 채용박람회 개최",
        ],
        "keywords": [],
        # go.kr / ac.kr: a government body or university announcing its own exam or programme.
        "official_domains": ["exam.toeic.co.kr", "toeic.co.kr", "toeicswt.co.kr", "q-net.or.kr",
                             "gongmuwon.gosi.kr", "go.kr", "ac.kr"],
    },
    {
        "id": "hackathon",
        "name": "해커톤·공모전",
        "enabled": True,
        "queries": [
            "해커톤 {next_month_year}년 {next_month_ko} 본선 일정",
            "해커톤 {month_after_year}년 {month_after_ko} 개최 참가자 모집",
            "MLH hackathon {month_after} {month_after_year} dates",
            "hackathon {next_month} {next_month_year} dates registration",
            "아이디어톤 {next_month_year}년 {next_month_ko} 결선",
        ],
        "keywords": [],
        # Organiser pages: league and event platforms, and the government bodies and
        # universities that host hackathons in Korea (go.kr, ac.kr).
        "official_domains": ["mlh.io", "devpost.com", "luma.com", "lu.ma", "go.kr", "ac.kr"],
    },
    {
        "id": "devices",
        "name": "새 전자기기",
        "enabled": True,
        "queries": [
            "CES {next_year} schedule keynote date",
            "CES {next_year} 삼성 LG 전시 일정",
            "Galaxy Unpacked {next_year} date announced",
            "{next_month_year}년 {next_month_ko} 신제품 출시일 공식 발표",
            "launch event {month_after} {month_after_year} date announced smartphone laptop",
        ],
        "keywords": [],
        "official_domains": ["ces.tech", "samsung.com", "news.samsung.com", "apple.com", "lg.com",
                             "google.com", "blog.google"],
    },
]

DEFAULTS: dict = {
    "onboarded": False,     # the first-run interest picker has been shown
    "interests": DEFAULT_INTERESTS,
    "llm": {
        "provider": "mistral",
        "base_url": "https://api.mistral.ai/v1",
        # The model of the Task A experiments, served on the Mistral API (same key).
        "model": "deepseek-v4-1-flash-1017",
        "api_key_env": "MISTRAL_API_KEY",
        # USD per 1M tokens, Mistral price list read on 2026-11-29; check before relying on costs.
        "price_input": 0.30,
        "price_cached_input": 0.007,
        "price_output": 1.20,
        "timeout_s": 90,
        # Candidate extraction from 30 search results can need more than 2048 tokens
        # (a cut-off JSON reply dropped every hackathon candidate in a live run).
        "max_tokens": 4096,
    },
    "budget": {
        "daily_cost_usd": 1.00,
        "daily_searches": 100,
        "max_candidates_per_run": 9,   # shared across interests in turn
        "queries_per_interest": 5,
        "recent_days": 45,             # discovery searches only recent coverage
        # The harness-v3 checks need room: the calendar experiment used 8-14 turns per event.
        "max_tool_calls": 24,
        "max_external_calls": 12,
        "max_llm_turns": 24,
        "recheck_hours": 72,           # scheduled events are verified again this often
    },
    # Task A harness options for verification. v3: verbatim quote check, forecast rule,
    # in-page search. block_self_citation: the claim's own post is not its proof.
    "harness": {"v3": True, "block_self_citation": True},
    "schedule": {
        "enabled": False,      # demo use; turn on in Settings
        "daily_at": "09:00",   # local time of the machine
        "once_at": None,       # ISO time for a one-off run ("run in N minutes")
    },
}


def _merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def load_settings(path: str | Path) -> dict:
    path = Path(path)
    stored = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    return _merge(DEFAULTS, stored)


def save_settings(path: str | Path, settings: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(settings, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def load_secrets(env_path: str | Path) -> list[str]:
    """Load allow-listed keys from .env; return the names that were set, never values."""
    return load_env_file(env_path, keys=SECRET_KEYS)


def secret_status() -> dict[str, bool]:
    return {name: bool(os.environ.get(name)) for name in SECRET_KEYS}


_DOMAIN = re.compile(r"^(?=.{3,100}$)([a-z0-9-]+\.)+[a-z]{2,}$")


def clean_interests(raw) -> list[dict]:
    """Validate interests sent by the UI. Raises ValueError with a message for the user."""
    if not isinstance(raw, list) or not 1 <= len(raw) <= 8:
        raise ValueError("관심 분야는 1~8개여야 합니다.")
    out, ids = [], set()
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("관심 분야 형식이 올바르지 않습니다.")
        name = str(item.get("name") or "").strip()[:40]
        if not name:
            raise ValueError("관심 분야 이름이 비었습니다.")
        iid = re.sub(r"[^a-z0-9_-]", "", str(item.get("id") or "").lower())[:30] or f"custom{len(out) + 1}"
        while iid in ids:
            iid += "x"
        ids.add(iid)
        keywords = []
        for k in item.get("keywords") or []:
            k = re.sub(r"\s+", " ", str(k)).strip()[:40]
            if k and k not in keywords:
                keywords.append(k)
        if len(keywords) > 8:
            raise ValueError(f"'{name}'의 키워드는 8개까지입니다.")
        domains = []
        for d in item.get("official_domains") or []:
            d = str(d).strip().lower().removeprefix("https://").removeprefix("http://").removeprefix("www.").strip("/")
            if not _DOMAIN.match(d):
                raise ValueError(f"도메인 형식이 아닙니다: {d!r} (예: nintendo.com)")
            if d not in domains:
                domains.append(d)
        queries = [str(q)[:120] for q in (item.get("queries") or [])][:6]
        if not queries and not keywords:
            raise ValueError(f"'{name}'에 키워드를 하나 이상 넣어 주세요.")
        out.append({"id": iid, "name": name, "enabled": bool(item.get("enabled", True)),
                    "queries": queries, "keywords": keywords, "official_domains": domains})
    return out


def public_settings(settings: dict) -> dict:
    """Settings as the UI may see them, with key presence instead of values."""
    return {**copy.deepcopy(settings), "secrets": secret_status()}
