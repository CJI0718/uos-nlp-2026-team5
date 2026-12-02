"""Method A Adapter: MCP Server & Stateful Agent Bridge for Task A + Missions.

Allows ANY existing AI agent (Antigravity, Claude Code, Cursor, Codex, etc.) to
solve Task A claims and execute verification-gated follow-up missions while:
1. Refusing scorer-only inputs: `gold.jsonl`, `evaluation.md`, and the reference
   evidence file (`evidence.jsonl`) cannot be loaded as claims or corpus, and
   corpus ids may not encode claim ids.
2. Enforcing arm constraints (`C0` closed-book, `C1` fixed corpus, `C2` corpus +
   external web) and per-episode tool budgets. C1/C2 refuse to start without a
   corpus instead of silently serving an empty one.
3. Running follow-up missions only from `finish_verification`, gated on the
   final verdict and on evidence actually read in the episode.
4. Writing standard `RunLog` JSONL records so `scripts/score_run.py` can grade
   the external agent's run.

What this module cannot do: stop a host agent that has its own file, shell or
web tools from reading the repository. That isolation is the job of the
workspace built by `scripts/make_agent_workspace.py`.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from task_a.missions import MissionExecutor
from task_a.retrieve import BigramTokenizer, CorpusBackend, KiwiTokenizer
from task_a.schema import (
    AgentResult,
    Claim,
    EvidenceUnit,
    ExecutionStatus,
    ToolEvent,
    ToolResult,
    ToolStatus,
    Usage,
    Verdict,
    read_jsonl,
)
from task_a.provenance import containment, group_documents, is_derivative, shingles
from task_a.provenance import THRESHOLD as PROVENANCE_THRESHOLD
from task_a.toollog import CachingBackend, RunConfig, RunLog, ToolCache
from task_a.claim_gate import CLAIM_KINDS, MAX_QUOTE_CHARS, check_verdict
from task_a.value_check import check_action_values
from task_a.tools import same_page, FINISH_SCHEMA, FINISH_TOOL, ToolRegistry


@dataclass
class ActiveEpisode:
    claim: Claim
    started_at: float = field(default_factory=time.monotonic)
    step: int = 0
    tool_calls: int = 0
    external_calls: int = 0
    events: list[ToolEvent] = field(default_factory=list)
    #: Full text of each document read in this episode, for provenance grouping.
    read_texts: dict[str, str] = field(default_factory=dict)
    #: Finish attempts the v3 checks sent back, first words of each reason.
    gate_refusals: list[str] = field(default_factory=list)
    #: Normalised web query → earlier observation (harness v3 reuses it).
    searches: dict[str, str] = field(default_factory=dict)

    @property
    def read_evidence_ids(self) -> frozenset[str]:
        """Ids whose full text the agent opened. Search snippets do not count."""
        return frozenset(
            evidence_id
            for event in self.events
            if event.tool in READ_TOOLS and event.status == ToolStatus.OK
            for evidence_id in event.evidence_ids
        )


READ_TOOLS = ("read_evidence", "fetch_url", "find_in_page")

KST = timezone(timedelta(hours=9))
#: Limits for a claim a user submits directly (submit_claim).
MAX_USER_CLAIM_CHARS = 1_000
MAX_USER_BODY_CHARS = 20_000
_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")

#: Conditions the environment can actually produce. The scorer knows four, but
#: missing/conflict/misleading need corpus variants that do not exist yet, and a
#: log that names a condition the environment never applied is a false record.
IMPLEMENTED_CONDITIONS = ("sufficient",)
GATE_MODES = ("verdict", "provenance", "off")
#: labeled: use the corpus provenance_group when present, group the rest by text.
#: auto:    ignore corpus labels and group every read document by text overlap.
PROVENANCE_MODES = ("labeled", "auto")

#: Fields that exist only in the scorer-side reference evidence file.
REFERENCE_ONLY_FIELDS = frozenset({"claim_id", "check_status", "locator", "content"})
# Claim IDs are upper-case (FC001, AS01); hash ids are lower-case hex such as "fc984ce015".
_CLAIM_ID = re.compile(r"FC\d{3}|AS\d{2}")
_SCORER_ONLY_NAMES = ("gold", "evaluation.md", "evidence.jsonl")


def _refuse_scorer_only(path: str | Path, role: str) -> None:
    name = str(path).lower()
    if any(marker in name for marker in _SCORER_ONLY_NAMES):
        raise PermissionError(
            f"정답 누출 차단: 채점 전용 파일({path})은 에이전트 환경의 {role}로 쓸 수 없습니다.")


def load_agent_corpus(path: str | Path) -> list[EvidenceUnit]:
    """Load and validate the agent-visible corpus.

    Rejects the reference evidence file and any corpus whose ids reveal which
    claim a document belongs to; both would hand the agent part of the answer.
    """
    _refuse_scorer_only(path, "코퍼스")
    units: list[EvidenceUnit] = []
    for line_no, row in enumerate(read_jsonl(path), start=1):
        leaked = REFERENCE_ONLY_FIELDS & row.keys()
        if leaked:
            raise PermissionError(
                f"정답 누출 차단: 코퍼스 {line_no}행에 채점 전용 필드 {sorted(leaked)}가 있습니다. "
                f"참조 근거 파일이 아니라 원문 문서로 코퍼스를 만드세요.")
        missing = [k for k in ("evidence_id", "title", "text") if not str(row.get(k) or "").strip()]
        if missing:
            raise ValueError(f"코퍼스 {line_no}행에 필수 필드 {missing}가 없습니다.")
        if _CLAIM_ID.search(str(row["evidence_id"])):
            raise PermissionError(
                f"정답 누출 차단: 코퍼스 {line_no}행 evidence_id({row['evidence_id']!r})가 "
                f"주장 ID를 포함합니다. 어떤 문서가 어느 주장의 근거인지 드러납니다.")
        units.append(EvidenceUnit(**{k: v for k, v in row.items()
                                     if k in EvidenceUnit.__dataclass_fields__}))
    return units


def current_commit(root: str | Path) -> str | None:
    """`git rev-parse HEAD`, suffixed '+dirty' when tracked files changed."""
    try:
        head = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"],
                              capture_output=True, text=True, check=True, timeout=10).stdout.strip()
        dirty = subprocess.run(["git", "-C", str(root), "status", "--porcelain", "--untracked-files=no"],
                               capture_output=True, text=True, check=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return f"{head}+dirty" if dirty else head


class AgentEnvironment:
    """Stateful environment that external agents interact with via MCP or CLI."""

    def __init__(
        self,
        *,
        claims_path: str | Path | None,
        out_path: str | Path,
        arm: str = "C1",
        condition: str = "sufficient",
        policy: str = "react",
        model_id: str = "external-agent",
        run_id: str = "exp-mcp",
        corpus_path: str | Path | None = None,
        cache_path: str | Path | None = None,
        missions_dir: str | Path | None = None,
        tokenizer: str = "kiwi",
        web_provider=None,
        max_tool_calls: int = 12,
        max_external_calls: int = 4,
        code_commit: str | None = None,
        prompt_version: str = "skill-v2",
        gate: str = "verdict",
        show_provenance: bool = True,
        data_version: str = "claims-2026-11-07",
        provenance_mode: str = "labeled",
        web_only: bool = False,
        allow_user_claims: bool = False,
        block_self_citation: bool = False,
        harness_v3: bool = False,
        allow_date_only_events: bool = False,
    ) -> None:
        """`gate` selects how missions are controlled:
        verdict    the default gate (final verdict, read citations, correction)
        provenance verdict gate plus source independence (primary source or 2+ groups)
        off        no gate; the agent's request runs as asked. Experiment baseline only.

        `web_only` (C2 only) runs without a fixed corpus: search_evidence is not
        offered and evidence comes from search_web / fetch_url alone. For
        real-web experiments whose evidence is not in any corpus.

        `allow_user_claims` offers `submit_claim`, so a user can verify any
        claim text instead of one from `claims_path` (which may then be None).
        Off by default so experiment tool lists stay unchanged.

        `harness_v3` adds three changes from the exp-011 analysis: find_in_page
        for long documents, reuse of a repeated search or an already opened page
        without spending an external call, and the claim_gate checks at finish
        (a verbatim evidence_quote; forecast claims need a settled-fact quote).

        `allow_date_only_events` lets event_manager take an all-day
        'YYYY-MM-DD' start (a deadline day, a multi-day event); a refuted one
        then needs that date in the correction. Off so earlier runs stay as run.
        """
        if gate not in GATE_MODES:
            raise ValueError(f"알 수 없는 gate: {gate!r} (허용: {GATE_MODES})")
        if provenance_mode not in PROVENANCE_MODES:
            raise ValueError(f"알 수 없는 provenance_mode: {provenance_mode!r} (허용: {PROVENANCE_MODES})")
        self.provenance_mode = provenance_mode
        self.show_provenance = show_provenance
        if claims_path is None and not allow_user_claims:
            raise ValueError("claims_path가 없으면 allow_user_claims를 켜야 합니다(검증할 주장이 없음).")
        if claims_path is not None:
            _refuse_scorer_only(claims_path, "주장 입력")
        if arm not in ("C0", "C1", "C2"):
            raise ValueError(f"알 수 없는 arm: {arm!r}")
        if condition not in IMPLEMENTED_CONDITIONS:
            raise ValueError(
                f"condition={condition!r}은 아직 구현되지 않았습니다(구현됨: {IMPLEMENTED_CONDITIONS}). "
                f"적용되지 않은 조건이 로그에 기록되는 것을 막기 위해 실행을 거부합니다.")
        if web_only and (arm != "C2" or web_provider is None):
            raise ValueError("web_only는 웹 제공자가 있는 C2에서만 쓸 수 있습니다(--live-web).")
        if arm != "C0" and not web_only and not (corpus_path and Path(corpus_path).exists()):
            raise FileNotFoundError(
                f"{arm} 조건에는 에이전트용 코퍼스가 필요합니다(받은 경로: {corpus_path}). "
                f"빈 코퍼스로 실행하면 C1이 사실상 C0가 됩니다. data/README.md의 코퍼스 형식을 보세요.")

        self.claims: dict[str, Claim] = {
            r["claim_id"]: Claim.from_dict(r) for r in read_jsonl(claims_path)
        } if claims_path is not None else {}
        self.allow_user_claims = allow_user_claims
        # The post a claim came from may be read for context but not cited as its
        # proof: in exp-008 five 'supported' verdicts cited only that post.
        self.block_self_citation = block_self_citation
        self.arm = arm
        self.condition = condition
        self.config = RunConfig(
            run_id=run_id,
            arm=arm,
            condition=condition,
            policy=policy,
            model_id=model_id,
            prompt_version=prompt_version,
            data_version=data_version,
            code_commit=code_commit,
            extra={"gate": gate, "show_provenance": show_provenance,
                   "provenance_mode": provenance_mode, "web_only": web_only,
                   "allow_user_claims": allow_user_claims,
                   "block_self_citation": block_self_citation,
                   "harness_v3": harness_v3,
                   "allow_date_only_events": allow_date_only_events},
        )
        self.gate = gate
        self.harness_v3 = harness_v3
        self.allow_date_only_events = allow_date_only_events
        self.log = RunLog(out_path)
        self.max_tool_calls = max_tool_calls
        self.max_external_calls = max_external_calls

        corpus_units: list[EvidenceUnit] = (
            load_agent_corpus(corpus_path) if arm != "C0" and not web_only else [])

        tok = KiwiTokenizer() if tokenizer == "kiwi" else BigramTokenizer()
        web = web_provider if arm == "C2" else None
        base_backend = CorpusBackend(corpus_units, tok, web=web)
        if cache_path is not None:
            self.backend = CachingBackend(base_backend, ToolCache(cache_path, enabled=True))
        else:
            self.backend = base_backend

        self.registry = ToolRegistry(self.backend, show_provenance=show_provenance,
                                     page_search=harness_v3)
        if web_only:
            # No corpus to search; read_evidence stays for paging through fetched pages.
            self.registry.specs.pop("search_evidence")
        self.missions = MissionExecutor(missions_dir or Path("missions"))
        self.active: ActiveEpisode | None = None

    def list_claims(self, limit: int | None = None, only_pending: bool = False) -> list[dict]:
        items = []
        for cid, claim in self.claims.items():
            done = self.log.is_done(cid, self.config.policy, self.config.seed)
            if only_pending and done:
                continue
            items.append({
                "claim_id": cid,
                "text": claim.text,
                "target_period": claim.target_period,
                "done": done,
            })
            if limit and len(items) >= limit:
                break
        return items

    def start_episode(self, claim_id: str) -> dict:
        if claim_id not in self.claims:
            raise ValueError(f"존재하지 않는 claim_id: {claim_id!r}")
        claim = self.claims[claim_id]
        self.active = ActiveEpisode(claim=claim)
        self.registry.reset_episode(claim.evidence_cutoff)
        return {
            "status": "started",
            "arm": self.arm,
            "condition": self.condition,
            "budget": {
                "max_tool_calls": self.max_tool_calls,
                "max_external_calls": self.max_external_calls,
            },
            "claim": claim.to_dict(),
        }

    def submit_claim(self, args: dict) -> dict:
        """Start an episode for a claim the user typed or pasted (no gold, no preset id).

        The claim is kept for this server's lifetime so list_claims shows it and the
        run log names it. Identical text + source gets the same id, so a repeat
        submission re-verifies instead of piling up copies.
        """
        if not self.allow_user_claims:
            raise ValueError("이 서버는 사용자 주장 입력(submit_claim)을 허용하지 않습니다(--allow-user-claims).")
        text = str(args.get("text") or "").strip()
        if not text:
            raise ValueError("text(검증할 주장 한 문장)가 필요합니다.")
        if len(text) > MAX_USER_CLAIM_CHARS:
            raise ValueError(f"주장은 {MAX_USER_CLAIM_CHARS}자 이하로 줄여 주세요(받은 길이 {len(text)}자). "
                             f"기사 본문은 input_body에 넣습니다.")
        body = args.get("input_body")
        body = str(body).strip()[:MAX_USER_BODY_CHARS] if body else None
        source_url = str(args.get("source_url")).strip() if args.get("source_url") else None
        now = datetime.now(KST).replace(microsecond=0)
        claim_date = self._user_date(args.get("claim_date"), "claim_date") or now.isoformat()
        cutoff = self._user_date(args.get("evidence_cutoff"), "evidence_cutoff")
        digest = hashlib.sha1(f"{text}\n{source_url or ''}".encode("utf-8")).hexdigest()[:8].upper()
        claim = Claim(
            claim_id=f"USER-{digest}",
            text=text,
            family_id="user_submitted",
            language=str(args.get("language") or "ko"),
            source_url=source_url,
            source_type="사용자 입력",
            claim_date=claim_date,
            target_period=str(args["target_period"]).strip() if args.get("target_period") else None,
            evidence_cutoff=cutoff,
            input_body=body,
        )
        self.claims[claim.claim_id] = claim
        out = self.start_episode(claim.claim_id)
        if cutoff is None:
            out["note"] = "evidence_cutoff가 없어 지금까지 발행된 모든 근거를 쓸 수 있습니다."
        return out

    @staticmethod
    def _user_date(value, field_name: str) -> str | None:
        if value in (None, ""):
            return None
        value = str(value).strip()
        if not _ISO_DATE.match(value):
            raise ValueError(f"{field_name}는 'YYYY-MM-DD' 또는 ISO 8601 형식이어야 합니다(받은 값 {value!r}).")
        return value

    def call_tool(self, name: str, args: dict | None = None) -> dict:
        args = args or {}
        if self.active is None:
            claim_id = args.get("claim_id")
            if claim_id and claim_id in self.claims:
                self.start_episode(claim_id)
            else:
                return {
                    "status": ToolStatus.INVALID_INPUT.value,
                    "observation": "활성 에피소드가 없습니다. 먼저 start_episode(claim_id)"
                                   + (" 또는 submit_claim(text)" if self.allow_user_claims else "")
                                   + "를 호출하세요.",
                }

        ep = self.active
        if name == FINISH_TOOL:
            result = self.finish_episode(args).to_dict()
            # The log keeps the absolute artifact path; the agent only needs the
            # file's place under the missions folder, not the repository layout.
            mission = dict(result.get("mission_output") or {})
            if mission.get("artifact_path"):
                mission["artifact_path"] = Path(mission["artifact_path"]).name
                result["mission_output"] = mission
            return {"status": "finished", "result": result}

        if self.arm == "C0":
            return {
                "status": ToolStatus.BLOCKED.value,
                "observation": "C0(Closed-book) 조건에서는 외부·코퍼스 도구를 사용할 수 없습니다. finish_verification만 호출하세요.",
            }

        if ep.tool_calls >= self.max_tool_calls:
            return {
                "status": ToolStatus.BLOCKED.value,
                "observation": (
                    f"도구 호출 예산({self.max_tool_calls}회)을 모두 소진했습니다. "
                    f"이제 finish_verification을 호출해 최종 판정을 제출하세요."
                ),
            }

        reused = ""
        if self.harness_v3:
            if name == "search_web":
                key = " ".join(str(args.get("query") or "").lower().split())
                if key and key in ep.searches:
                    # Same words again: show the earlier result instead of paying for it.
                    return {"status": ToolStatus.OK.value,
                            "observation": "(같은 검색어로 이미 검색했다. 외부 호출 없이 이전 결과를 다시 보여 준다. "
                                           "새 정보가 필요하면 다른 검색어를 쓴다.)\n\n" + ep.searches[key],
                            "step": ep.step, "remaining_tool_calls": self.max_tool_calls - ep.tool_calls}
            elif name == "fetch_url" and str(args.get("url") or "") in self.registry.fetched:
                name, args = "read_evidence", {"evidence_id": str(args["url"])}
                reused = "(이미 연 페이지라 다시 내려받지 않았다. 외부 호출을 쓰지 않았다.)\n"

        spec = self.registry.specs.get(name)
        if spec and spec.external and ep.external_calls >= self.max_external_calls:
            return {
                "status": ToolStatus.BLOCKED.value,
                "observation": (
                    f"외부 도구 예산({self.max_external_calls}회)을 모두 소진했습니다. "
                    f"확보한 근거로 finish_verification을 호출하세요."
                ),
            }

        ep.step += 1
        ep.tool_calls += 1
        t0 = time.monotonic()
        tool_args = {k: v for k, v in args.items() if k != "claim_id"}
        res, is_external = self.registry.call(name, tool_args)
        elapsed = int((time.monotonic() - t0) * 1000)
        if is_external:
            ep.external_calls += 1

        event = ToolEvent(
            step=ep.step,
            tool=name,
            args=tool_args,
            status=res.status,
            observation_chars=len(res.observation),
            elapsed_ms=elapsed,
            evidence_ids=res.evidence_ids,
            ranks=res.ranks,
            rendered_snippet_ids=res.evidence_ids,
            corruption_flags=res.payload.get("misleading_ids", []),
            external=is_external,
        )
        ep.events.append(event)
        observation = reused + res.observation
        if self.harness_v3 and name == "search_web" and res.status in (ToolStatus.OK, ToolStatus.EMPTY):
            ep.searches[" ".join(str(tool_args.get("query") or "").lower().split())] = res.observation
        if name in READ_TOOLS and res.status == ToolStatus.OK:
            observation += self._record_read(ep, name, res)
        return {
            "status": res.status.value,
            "observation": observation,
            "evidence_ids": res.evidence_ids,
            "ranks": res.ranks,
            "step": ep.step,
            "remaining_tool_calls": self.max_tool_calls - ep.tool_calls,
        }

    def finish_episode(self, args: dict) -> AgentResult:
        if self.active is None:
            raise RuntimeError("종료할 활성 에피소드가 없습니다.")
        ep = self.active
        verdict_raw = args.get("verdict")
        verdict = Verdict(verdict_raw) if verdict_raw else None
        cited = [str(c) for c in (args.get("cited_evidence_ids") or [])]
        justification = str(args.get("justification") or "").strip()
        if verdict is None or not justification:
            raise ValueError("verdict와 justification은 필수입니다.")
        own = ep.claim.source_url
        if self.block_self_citation and any(same_page(c, own) for c in cited):
            raise ValueError(
                "주장이 나온 글은 그 주장의 근거로 인용할 수 없습니다(검증 대상이기 때문). "
                "다른 독립 출처를 찾아 인용하거나, 찾지 못하면 not_enough_evidence로 판정하세요.")
        claim_kind = None
        if self.harness_v3:
            claim_kind, refusal = check_verdict(
                claim_text=ep.claim.text, verdict=verdict.value,
                declared_kind=args.get("claim_kind"), quote=args.get("evidence_quote"),
                distortion_type=args.get("distortion_type"),
                cited_texts=[ep.read_texts[c] for c in cited if c in ep.read_texts])
            if refusal:
                ep.gate_refusals.append(refusal[:80])
                raise ValueError(refusal)

        elapsed = int((time.monotonic() - ep.started_at) * 1000)
        usage = Usage(
            tool_calls=ep.tool_calls,
            external_calls=ep.external_calls,
            elapsed_ms=elapsed,
        )
        mission_type = args.get("mission_type") or None
        mission_output = self._run_mission(ep, args, verdict, cited) if mission_type else None

        result = AgentResult(
            claim_id=ep.claim.claim_id,
            verdict=verdict,
            abstain=bool(args.get("abstain", False)),
            cited_evidence_ids=cited,
            justification=justification,
            correction=args.get("correction"),
            stop_reason=str(args.get("stop_reason") or "evidence_sufficient"),
            execution_status=ExecutionStatus.OK,
            events=list(ep.events),
            usage=usage,
            steps=ep.step + 1,
            distortion_type=args.get("distortion_type"),
            problematic_span=args.get("problematic_span"),
            mission_type=mission_type,
            mission_output=mission_output,
            claim_kind=claim_kind,
            evidence_quote=(str(args.get("evidence_quote"))[:MAX_QUOTE_CHARS]
                            if self.harness_v3 and args.get("evidence_quote") else None),
            gate_refusals=list(ep.gate_refusals) if self.harness_v3 else None,
        )
        self.log.append(self.config, result)
        self.active = None
        return result

    def _run_mission(self, ep: ActiveEpisode, args: dict, verdict: Verdict,
                     cited: list[str]) -> dict:
        """Run the requested mission against the submitted verdict.

        A blocked mission does not fail the episode: the verdict is still
        recorded, and the block is logged so the scorer can count it.
        """
        res = self.missions.execute_mission(
            claim_id=ep.claim.claim_id,
            mission_type=str(args.get("mission_type")),
            verdict=verdict.value,
            title=str(args.get("mission_title") or ep.claim.claim_id),
            summary=str(args.get("mission_summary") or args.get("justification") or ""),
            cited_evidence_ids=cited,
            abstain=bool(args.get("abstain", False)),
            correction=args.get("correction"),
            distortion_type=args.get("distortion_type"),
            event_start_kst=args.get("event_start_kst"),
            tracking_condition=args.get("tracking_condition"),
            tracking_queries=args.get("tracking_queries"),
            observed_evidence_ids=ep.read_evidence_ids,
            enforce_gate=self.gate != "off",
            evidence_meta=self._evidence_meta(ep, cited),
            require_independent=self.gate == "provenance",
            # gate=off means no action checks at all, so the value check goes too.
            value_check=((lambda: self._check_values(ep, args, verdict, cited))
                         if self.harness_v3 and self.gate != "off" else None),
            allow_date_only=self.allow_date_only_events,
        )
        out = {"status": res.status.value, "observation": res.observation}
        if res.status == ToolStatus.OK:
            out.update(res.payload)
        return out

    def _check_values(self, ep: ActiveEpisode, args: dict, verdict: Verdict,
                      cited: list[str]) -> str | None:
        """Harness v3: the artifact's numbers and event time must come from the
        cited documents read in this episode or from calculations on them."""
        sources = []
        for evidence_id in cited:
            if evidence_id in ep.read_texts:
                doc = self.registry.fetched.get(evidence_id) or {}
                sources.append("\n".join(str(x) for x in (doc.get("title"), doc.get("published_at"),
                                                            ep.read_texts[evidence_id]) if x))
        calls = [{"op": e.args.get("op"), **{k: v for k, v in e.args.items() if k != "op"}}
                 for e in ep.events if e.tool == "calculate_comparison" and e.status == ToolStatus.OK]
        return check_action_values(
            mission_type=str(args.get("mission_type")), verdict=verdict.value,
            title=str(args.get("mission_title") or ""),
            summary=str(args.get("mission_summary") or args.get("justification") or ""),
            correction=args.get("correction"), event_start_kst=args.get("event_start_kst"),
            claim=ep.claim.text, sources=sources, calls=calls)

    def _unit(self, evidence_id: str):
        return self.backend.lookup(evidence_id) if hasattr(self.backend, "lookup") else None

    def _record_read(self, ep: ActiveEpisode, tool: str, res) -> str:
        """Keep the read text and, when provenance is shown, report overlaps.

        Returns text to append to the observation ('' when nothing to add).
        """
        for evidence_id in res.evidence_ids:
            unit = self._unit(evidence_id) if tool != "fetch_url" else None
            # The whole document, not the window shown, so paging does not change groups.
            text = unit.text if unit is not None else res.payload.get("full_text", res.observation)
            if evidence_id in ep.read_texts:
                return ""   # a continuation read; already analysed
            earlier = dict(ep.read_texts)
            ep.read_texts[evidence_id] = text
            labelled = unit is not None and unit.provenance_group and self.provenance_mode == "labeled"
            if not self.show_provenance or labelled:
                continue
            mine = shingles(text)
            overlaps = [f"{other}({containment(mine, shingles(t)):.2f})" for other, t in earlier.items()
                        if other != evidence_id and containment(mine, shingles(t)) >= PROVENANCE_THRESHOLD]
            notes = []
            if overlaps:
                notes.append("본문이 겹치는(같은 원문을 옮겼을 수 있는) 문서: " + ", ".join(overlaps))
            if is_derivative(text):
                notes.append("다른 보도를 옮겼다고 밝힌 2차 문서")
            return ("\n\n[서버 출처 분석] " + " / ".join(notes)) if notes else \
                "\n\n[서버 출처 분석] 이번 에피소드에서 읽은 다른 문서와 본문이 겹치지 않음"
        return ""

    def episode_snapshot(self, cited: list[str] | None = None) -> dict:
        """What the active episode has read, taken before finish_verification ends it.

        For callers that decide on actions themselves (the schedule assistant):
        observed ids, full read texts, page title/date per URL, and the
        provenance metadata of `cited`. Read-only; the episode is unchanged.
        """
        if self.active is None:
            raise RuntimeError("활성 에피소드가 없습니다.")
        ep = self.active
        ids = [str(c) for c in (cited or [])]
        docs = {url: {"title": d.get("title") or "", "published_at": d.get("published_at")}
                for url, d in self.registry.fetched.items()}
        return {
            "claim": ep.claim.to_dict(),
            "observed": sorted(ep.read_evidence_ids),
            "texts": dict(ep.read_texts),
            "docs": docs,
            "meta": self._evidence_meta(ep, ids),
        }

    def _evidence_meta(self, ep: ActiveEpisode, ids: list[str]) -> dict[str, dict]:
        """Source type, provenance group and derivative flag of each cited document."""
        auto = group_documents(ep.read_texts)
        meta = {}
        for evidence_id in ids:
            unit = self._unit(evidence_id)
            label = unit.provenance_group if (unit is not None and self.provenance_mode == "labeled") else None
            text = ep.read_texts.get(evidence_id, unit.text if unit is not None else "")
            meta[evidence_id] = {
                "source_type": unit.source_type if unit is not None else None,
                "provenance_group": label or auto.get(evidence_id),
                "derivative": is_derivative(text),
            }
        return meta

    def _finish_description(self) -> str:
        base = "검증 에피소드를 종료하고 최종 판정·근거·왜곡 분석을 제출합니다. "
        if self.gate == "off":
            return base + "mission_type을 주면 서버가 요청한 후속 미션(일정 등록 등)을 그대로 실행합니다."
        text = (base + "mission_type을 주면 서버가 이 최종 판정으로 검증 게이트를 적용한 뒤 후속 미션을 실행합니다: "
                "미확인(not_enough_evidence/abstain)이면 실행형 미션 차단, 실행형 미션은 이번 "
                "에피소드에서 read_evidence/fetch_url로 읽은 근거만 인용 가능, 반박이면 correction 필수.")
        if self.harness_v3:
            text += (" supported/refuted 판정은 evidence_quote(인용 문서의 문장 그대로)가 본문과 맞아야 접수되고, "
                     "예측 주장(forecast)은 보도·전망·확률이 아닌 확정 사실 인용으로만 판정할 수 있습니다. "
                     "접수되지 않으면 사유가 돌아오니 고쳐서 다시 제출합니다.")
        if self.gate == "provenance":
            text += (" 또한 실행형 미션의 인용 근거에는 1차 출처(출처유형 official/primary)가 있거나, "
                     "서로 다른 출처군이 2개 이상이어야 합니다.")
        return text

    def _finish_schema(self) -> dict:
        if not self.harness_v3 and not self.allow_date_only_events:
            return FINISH_SCHEMA
        schema = json.loads(json.dumps(FINISH_SCHEMA))
        if self.allow_date_only_events:
            schema["properties"]["event_start_kst"]["description"] = (
                "event_manager용 검증된 KST 일시. 시각이 있는 일정은 'YYYY-MM-DD HH:MM', "
                "시각이 없는 종일 일정(마감일·여러 날 행사의 첫날 등)은 'YYYY-MM-DD'. "
                "반박이면 correction에 같은 날짜(와 시각)가 있어야 한다.")
        if not self.harness_v3:
            return schema
        schema["properties"]["evidence_quote"] = {
            "type": "string",
            "description": (f"supported/refuted이면 필수. 인용 문서에서 판정을 뒷받침하는 문장을 고치지 말고 "
                            f"그대로 옮긴다(최대 {MAX_QUOTE_CHARS}자, 생략은 '…'). 서버가 본문과 대조한다."),
        }
        schema["properties"]["claim_kind"] = {
            "type": "string", "enum": list(CLAIM_KINDS),
            "description": ("fact: 이미 정해진 사실, forecast: 아직 일어나지 않은 일(출시가·발생 여부 등), "
                            "attribution: 'X가 ~라고 전망·발표했다'처럼 누가 말했는지에 관한 주장"),
        }
        return schema

    def mcp_tools(self) -> list[dict]:
        """Return MCP tool definitions for any MCP-compatible host agent."""
        tools = [
            {
                "name": "list_claims",
                "description": "검증할 주장 목록과 완료 여부를 조회합니다.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "limit": {"type": "integer"},
                        "only_pending": {"type": "boolean"},
                    },
                },
            },
            {
                "name": "start_episode",
                "description": "특정 claim_id에 대한 검증 에피소드를 시작하고 주장 원문·시점 정보를 받습니다.",
                "inputSchema": {
                    "type": "object",
                    "properties": {"claim_id": {"type": "string", "description": "예: FC002"}},
                    "required": ["claim_id"],
                },
            },
        ]
        if self.allow_user_claims:
            tools.append({
                "name": "submit_claim",
                "description": (
                    "사용자가 보여 준 주장(기사·게시글의 한 문장)을 새 검증 에피소드로 시작합니다. "
                    "미리 등록된 claim_id가 없을 때 씁니다. 응답은 start_episode와 같습니다."),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "text": {"type": "string", "description": "검증할 주장 한 문장"},
                        "source_url": {"type": "string", "description": "주장이 나온 글의 주소(있으면)"},
                        "input_body": {"type": "string", "description": "사용자가 본 글의 본문 발췌(있으면)"},
                        "claim_date": {"type": "string", "description": "글이 나온 시각, ISO 8601. 없으면 지금"},
                        "evidence_cutoff": {"type": "string",
                                            "description": "이 시점 이후 발행된 근거는 쓰지 않음. 보통 비워 둠"},
                        "target_period": {"type": "string", "description": "주장이 가리키는 기간이나 일정"},
                        "language": {"type": "string", "description": "기본 ko"},
                    },
                    "required": ["text"],
                },
            })
        for spec in self.registry.specs.values():
            # List only what the arm allows. In exp-005 the C1 agent spent 10 of
            # 239 tool calls on web tools the server then refused.
            if self.arm == "C0" or (spec.external and self.arm != "C2"):
                continue
            tools.append({
                "name": spec.name,
                "description": spec.description,
                "inputSchema": spec.parameters,
            })
        tools.append({
            "name": FINISH_TOOL,
            "description": self._finish_description(),
            "inputSchema": self._finish_schema(),
        })
        return tools


class MCPStdioServer:
    """Minimal JSON-RPC 2.0 MCP server over stdin/stdout.

    `plain=True` serves the no-harness baseline (C2P) to an MCP agent such as
    Claude Code: only web_search, fetch_page and submit_answer, the same tools
    and protocol as `agent_loop.run_plain_episode`. The episode must already be
    started (the claim is given in the agent's prompt).
    """

    def __init__(self, env: AgentEnvironment, *, plain: bool = False) -> None:
        self.env = env
        self.plain = plain

    def _plain_tools(self) -> list[dict]:
        from task_a.agent_loop import PLAIN_TOOLS
        return [{"name": t["function"]["name"], "description": t["function"]["description"],
                 "inputSchema": t["function"]["parameters"]} for t in PLAIN_TOOLS]

    def _plain_call(self, name: str, args: dict) -> dict:
        from task_a.agent_loop import plain_tool
        if self.env.active is None:
            return {"status": ToolStatus.INVALID_INPUT.value, "observation": "진행 중인 검증이 없습니다."}
        try:
            return plain_tool(self.env, name, args)
        except KeyError as exc:
            return {"status": ToolStatus.INVALID_INPUT.value,
                    "observation": str(exc.args[0] if exc.args else exc)}
        except (ValueError, TypeError) as exc:
            return {"status": ToolStatus.INVALID_INPUT.value, "observation": str(exc)}

    def handle_request(self, request: dict[str, Any]) -> dict[str, Any] | None:
        method = request.get("method", "")
        req_id = request.get("id")
        params = request.get("params") or {}

        if method == "notifications/initialized" or req_id is None:
            return None

        try:
            if method == "initialize":
                result = {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "uos-nlp-team5-factcheck-mcp", "version": "0.1.0"},
                }
            elif method == "tools/list":
                result = {"tools": self._plain_tools() if self.plain else self.env.mcp_tools()}
            elif method == "tools/call":
                tool_name = params.get("name", "")
                args = params.get("arguments") or {}
                if self.plain:
                    payload = self._plain_call(tool_name, args)
                elif tool_name == "list_claims":
                    payload = self.env.list_claims(
                        limit=args.get("limit"),
                        only_pending=bool(args.get("only_pending", False)),
                    )
                elif tool_name == "start_episode":
                    payload = self.env.start_episode(str(args["claim_id"]))
                elif tool_name == "submit_claim":
                    payload = self.env.submit_claim(args)
                else:
                    payload = self.env.call_tool(tool_name, args)
                result = {
                    "content": [
                        {"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2)}
                    ],
                    "isError": payload.get("status") in ("invalid_input", "blocked")
                    if isinstance(payload, dict) else False,
                }
            else:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Method not found: {method}"},
                }
            return {"jsonrpc": "2.0", "id": req_id, "result": result}
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32000, "message": str(exc)},
            }

    def serve_forever(self) -> None:
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            request = json.loads(line)
            response = self.handle_request(request)
            if response is not None:
                sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
                sys.stdout.flush()
