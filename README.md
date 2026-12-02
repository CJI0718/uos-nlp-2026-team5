# UOS NLP 5조 · 근거를 확인해야만 행동하는 팩트체크 에이전트

2026년 서울시립대학교 NLP 수업 5조의 과제 저장소다.

주장 하나를 받으면 AI가 웹에서 근거를 찾아 지지 · 반박 · 근거 부족 중 하나로 판정한다. AI가 실제로 읽은 근거를 댔는지는 우리가 만든 서버가 검사한다. 검사를 통과한 경우에만 일정 등록 같은 다음 행동을 한다.

**예시:** "WWDC26 키노트는 한국시간 오전 3시에 시작한다"
→ Apple 공지(미국 서부 오전 10시)를 읽고 한국시간으로 계산
→ 오전 2시이므로 반박 → 맞는 시각으로 일정 만들기

(평가용으로 시각을 일부러 바꾼 주장이다.)

![달력 앱 화면: 2026년 12월 일정](docs/assets/readme/calendar.png)

*에이전트가 실제 웹에서 찾은 일정. 초록은 자동 등록, 노랑은 승인 대기.*

## 동작 과정

```mermaid
flowchart LR
    A["주장<br/>또는 일정 후보"] --> B["AI가 웹에서<br/>근거를 찾아 읽기"]
    B --> C["지지 · 반박 ·<br/>근거 부족 판정"]
    C --> D{"서버 검사<br/>읽은 근거인가?"}
    D -- "아니요: 이유를 알려주고 돌려보냄" --> B
    D -- "네" --> E["판정 기록"]
    E --> F{"등록 조건을 만족하나?"}
    F -- "확실함" --> G["일정 등록"]
    F -- "애매함" --> H["사람에게 묻기"]
    F -- "아직 모름" --> I["기다렸다가 다시 확인"]
```

*마지막 행동 부분은 달력 앱 기준이다.*

| 내용                              | 위치                                                                                                                                                       |
| --------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 달력 앱 열어 보기 (키·비용 없음) | [달력 앱 실행하기](#달력-앱-실행하기)                                                                                                                       |
| 조사한 논문과 주제 | [자료조사](#자료조사) |
| 주요 결과                         | [실험 결과](#실험-결과)                                                                                                                                     |
| 자세한 보고서                     | [기말 실험 보고서](docs/research/fact_checking/final-20261125/README.md) · [PDF](docs/research/fact_checking/final-20261125/final_report.pdf) (exp-016까지) |
| 실험 전체 목록                    | [results/](results/README.md)                                                                                                                               |

## 과제 수행 내용

과제는 2026-11-12 팀 내 전달 내용 기준이다. 정확한 요구는 교수님의 원본 안내를 확인한다.

| 과제                           | 수행 내용                                                                 |
| ------------------------------ | ------------------------------------------------------------------------- |
| 1. AI Agent로 풀 태스크 정하기 | 수치·날짜 중심의 팩트체크. 통과하면 후속 행동까지                        |
| 2. 평가데이터 50개 직접 작성   | [평가데이터 50개](data/task_a/evaluation_cases.md)                         |
| 3. 실제로 수행하기             | 여러 모델과 조건으로 [실험](results/README.md)                             |
| 4. 결과 분석                   | [보고서](docs/research/fact_checking/final-20261125/README.md)의 오류 분석 |
| 5. Action Item으로 개선 확인   | 규칙과 도구를 고치고 다시 실행해 비교                                     |

## 자료조사

8개 주제군에서 후보 49개를 조사한 뒤 팩트체크 Agent로 방향을 정했다. 그 뒤 팩트체크 논문과 평가 방법을 조사했다.

### 조사 과정

| 날짜 | 조사 내용 |
| --- | --- |
| 2026-10-11 | 최초 조사 |
| 2026-10-14 | 멀티모달 추가. 악보·스프레드시트·도식에서 직접 시각 처리와 구조화된 기호·도구 경로를 어떻게 공정하게 비교할지 조사하고, 논문 12편을 메모했다 |
| 2026-10-23 | 적응적 업무(X1–X7)와 강화학습·멀티모달(RL1–RL6) 추가. Exa로 17회 검색해 결과 항목 113개(중복 포함)를 탐색하고, 원자료 49개 URL을 직접 조회했다 |
| 이후 | 팩트체크 Agent로 큰 방향을 합의하고 문헌, 평가, 도구를 조사했다 |

전체 논문 정독, 코드 감사, 재현을 완료했다는 뜻은 아니다. 기존 후보집과 새 문헌집에 겹치는 논문은 두 번 세지 않는다.

### 주제 탐색

RAG, ReAct, 메모리, LLM/Agent alignment, Harness, 멀티모달 입력·기호/도구 생성의 기존 후보 36개에 적응적 업무 7개와 강화학습·멀티모달 6개를 더했다. 후보집의 참고자료는 논문 58편, 아이디어 1건, 공식 문서 1건이다. 개별 후보의 내용은 당시 제안으로 보존한다.

| 자료 | 내용 |
| --- | --- |
| [후보집](docs/research/candidates.md) · [구조화된 원자료](docs/research/candidates.json) | 후보 49개와 참고자료 60개 |
| [HTML Research Atlas](docs/research/research_catalog.html) | 전체 지도, 배경 이론, 후보, 자료, 비교, 논의 노트 |
| [적응적 업무 7가지](docs/research/agent_tasks_20261023.md) | Agent의 필요성을 검증하는 업무 |
| [강화학습·멀티모달 6가지](docs/research/rl_multimodal_20261023.md) | 강화학습과 멀티모달을 연계한 후보 |
| [멀티모달 비교 설계](docs/research/multimodal_comparison.md) | 비교 설계, 논문 12편 메모, 후보 MM1–MM6 |
| [추가 조사 기록](docs/research/update_20261023.md) | 추가 조사와 통합 변경 기록 |

<details>
<summary>HTML Research Atlas 사용법</summary>

1. [Research Atlas 파일](docs/research/research_catalog.html)을 열고 **Download raw file**로 내려받아 브라우저에서 연다. GitHub 파일 화면은 HTML을 실행하지 않는다.
2. 배경 이론과 후보·논문을 검색하고, 관심 후보를 최대 4개 **비교에 담기**로 나란히 본다.
3. 후보별 의견을 적고 **Markdown 내보내기**로 받은 파일을 PR이나 Issue에 공유한다.

HTML 한 파일에 CSS·JavaScript·데이터·상세 리서치가 들어 있어 오프라인으로 읽을 수 있다. 논문 원문 링크는 인터넷이 필요하다. 메모는 현재 브라우저에만 저장되며 팀원과 자동으로 동기화되지 않는다.

</details>

### 팩트체크 문헌과 설계

| 자료 | 내용 |
| --- | --- |
| [큰 방향 합의 기록](docs/decisions/001-fact-checking-direction.md) | 확정한 것과 당시 정하지 않은 것 |
| [팩트체크 Agent 구상](docs/research/fact_checking/README.md) | 합의한 큰 틀, 3개 track, 연구 질문 후보 6개 |
| [문헌 지도](docs/research/fact_checking/literature.md) | 논문 34편과 학위논문 1편, 확인 범위와 우리 실험의 연결 |
| [전체 원문 목록](docs/research/fact_checking/team_guide/원문_다운로드_현황.md) | 111편. PDF 90편을 포함하고 21편은 공식 원문 경로 제공 |
| [팀공유 문서](docs/research/fact_checking/team_guide/팀공유.md) | 논문 28편 소개, 태스크 비교, 전체 자료실 |
| [초기 주제 비교 안내](docs/research/fact_checking/team_guide/README.md) | Task 6개, 평가 50개 설계, 진짜/가짜 주장과 근거의 4조합 |
| [팩트체크 연구 가이드](docs/research/fact_checking/knowledge-revision/README.md) | [논문 업데이트 6편과 전체 31편 원문](docs/research/fact_checking/knowledge-revision/논문_업데이트와_원문.md), [Task와 문헌 슬라이드 16장](docs/research/fact_checking/knowledge-revision/Team5_Slides_EN.md) |
| [논문별 절별 해설](docs/research/fact_checking/midterm-20261103/readings/README.md) | 발표 32편과 보충 4편을 슬라이드 순서대로 한국어로 해설 |
| [발표 논문 읽기 지도](docs/research/fact_checking/midterm-20261103/발표논문_읽기지도.md) | 발표 논문 32편 |
| [평가 설계](docs/research/fact_checking/evaluation.md) | 50개 구성안, 강한 기준선, 판정·근거·비용·누출 통제 |
| [평가지표 질의응답](docs/research/fact_checking/midterm-20261103/ready-20261105/평가지표_질의응답_산식과근거.md) | 질문 40개와 가상 채점 예시 |
| [RSS/API·도구 후보](docs/research/fact_checking/tools.md) | 공식 자료 확인, 도구 역할, 이용조건, 실패 처리 |

## 평가데이터

실제 기사와 SNS 글을 바탕으로 만든 주장 50개다. 기존 데이터셋을 가져오지 않았다.

| 구분    | 내용                                                          |
| ------- | ------------------------------------------------------------- |
| 정답    | 지지 30 · 반박 14 · 근거 부족 6                             |
| 유형    | 수치·날짜 42 · 제품 사양 4 · 조건 4                        |
| 입력 글 | 기사·정보글 32 · SNS 글 10 · 실제 글의 값 하나를 바꾼 글 8 |
| 검수    | 50개 모두 1인이 근거를 열어 검수 ([기록](data/task_a/review/)) |

검증 성능만 보려고 주장은 미리 정해 두었다. 정답 파일은 에이전트에게 주지 않는다.

## 실험 결과

![하네스 유무에 따른 결과 비교](docs/assets/readme/results.svg)

같은 AI(DeepSeek V4.1 Flash)로 하네스가 있을 때와 없을 때를 비교했다. 하네스는 서버 검사, 도구, 지침(Skill)을 묶은 것이다. 두 쪽 모두 웹을 검색할 수 있다.

| 평가데이터 50개                 | 하네스 없음 ([exp-013](results/exp-013-plainweb-b25/summary.md)) | 하네스 있음 ([exp-012](results/exp-012-harness-v3/summary.md)) |
| ------------------------------- | --------------------------------------------------------------: | ------------------------------------------------------------: |
| 정답                            |                                                        42 (84%) |                                            **47 (94%)** |
| 원래 글이 아닌 출처로 맞힌 정답 |                                                        38 (76%) |                                            **47 (94%)** |
| 읽지 않은 문서를 근거로 댄 답   |                                                              33 |                                                   **0** |
| 비용                            |                                                           $1.51 |                                                         $3.26 |

이 비교에서는 하네스 쪽만 원래 글을 근거로 쓰지 못하게 했다. Skill만 뺀 실험([exp-014](results/exp-014-v3-no-skill/summary.md))도 정답이 47개였다.

| 다른 실험                                                                         | 하네스 없음  | 하네스 있음      |
| --------------------------------------------------------------------------------- | ------------ | ---------------- |
| [실제 기사·정리글 주장 29개](results/exp-024-real-claims/README.md): 정답         | 27           | 29               |
| 같은 실험: 읽지 않은 문서를 댄 답                                                 | 16           | **0**      |
| [앱이 찾은 일정 25개](results/exp-025-demo-plain/README.md): 맞는 날짜             | 23           | 23 (앱)          |
| 같은 실험: 읽지 않은 문서를 댄 채 등록                                            | 13           | **0** (앱) |
| [일정 21개](results/exp-022-calendar-harness-fix/calendar_summary.md): 올바른 등록 | **18** | 15 (고치기 전 7) |

모델별 정답 수는 다음과 같다.

| 모델                                                          |  하네스 없음 | 하네스 있음 |
| ------------------------------------------------------------- | -----------: | ----------: |
| [Gemini 4 Neon](results/exp-023-gemini-neon/summary.md) (10개) |            9 |          10 |
| [Claude Haiku](results/exp-019-haiku-web/summary.md) (50개)    |           35 |          36 |
| [Ministral 8B](results/exp-018-ministral8b/summary.md) (50개)  | **30** |          10 |

**요약**

- **근거:** 읽지 않은 문서를 근거로 댄 답이 사라졌다. 서버가 규칙으로 막은 결과다.
- **정답:** DeepSeek에서는 조금 늘었다. 실제 기사 주장에서는 2개 차이라 우연일 수 있다(p = 0.50).
- **작은 모델:** Ministral 8B는 정답이 30개에서 10개로 줄었다.
- **비용:** 50개를 푸는 비용이 $1.51에서 $3.26으로 늘었다(DeepSeek).

**보조 연구(최정일):** 틀린 근거를 일부러 섞었을 때와 모델 3개의 차이를 보았다. → [상충 근거 실험](docs/research/fact_checking/final-20261125/conflict-uptake-and-pivot.md)

## 한계

- 하네스를 고칠 때 본 50개로 다시 평가했다. 그래서 이 50개에 맞춰졌을 수 있다.
- 위 표의 결과는 조건마다 한 번씩 돌린 값이다.
- 실제 기사 29개에는 틀린 주장이 없어서 반박 성능은 보지 못했다.
- 서버는 인용한 문장이 문서에 있는지 검사한다. 그 문장이 주장을 실제로 뒷받침하는지는 주로 AI가 판단한다.
- 앱이 잘못 정정한 일정이 1개 있었다(토익 585회). 자동 등록되지 않고 승인 대기에서 멈췄다.

## 구조

<details>
<summary>서버가 무엇을 검사하는지 그림으로 보기</summary>

![서버 검사 구조](docs/research/fact_checking/final-20261125/server_gate.png)

</details>

| 구성                                                                                                | 역할                                                                                                                                    |
| --------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------- |
| **하네스 서버** ([src/task_a/mcp_server.py](src/task_a/mcp_server.py))                         | 에피소드마다 도구(근거 검색·열람, 문서 안 찾기, 계산기, 웹 검색·열기)를 주고, 판정 제출을 검사(검증 게이트)하고, 모든 호출을 기록한다 |
| **Skill** ([skills/factcheck-mission-agent/SKILL.md](skills/factcheck-mission-agent/SKILL.md)) | 검증 절차와 판정 기준 지침. 평가 사례는 들어 있지 않다(테스트로 확인)                                                                   |
| **실행기** ([scripts/run_task_a.py](scripts/run_task_a.py))                                    | 평가데이터 50개를 조건별로 돌리고 채점한다. 두 가지 방식으로 같은 서버를 쓴다                                                           |
| └ `--backend openai` (기본)                                                                      | OpenAI 호환 API 모델(Mistral, DeepSeek, OpenRouter 등)이 서버 도구를 직접 호출([agent_loop.py](src/task_a/agent_loop.py))                |
| └ `--backend claude`                                                                             | 주장마다 새 `claude -p` 세션이 MCP로 서버에 붙음(저장소 밖 작업 폴더에서 실행)                                                        |
| **MCP 서버** ([scripts/mcp_stdio.py](scripts/mcp_stdio.py))                                    | Claude Code 등 MCP를 쓰는 에이전트에 같은 하네스를 붙인다. 등록되지 않은 주장도 바로 검증할 수 있다                                     |
| **채점기** ([src/task_a/score_run.py](src/task_a/score_run.py))                                | 정답(`gold.jsonl`)을 여는 유일한 코드. 실행기의 `score`가 쓴다                                                                      |

## 달력 앱 실행하기

관심 분야의 일정을 스스로 찾고, 날짜를 검증해 달력에 넣는 앱이다. 확실하면 자동으로 넣고, 애매하면 사람에게 묻는다.

<table>
<tr><th>일정 상세와 근거</th><th>승인 대기 화면</th></tr>
<tr>
<td width="40%" valign="top"><img src="docs/assets/readme/event-detail.png" alt="CES 2027 웨이모 기조연설의 판정 이유와 읽은 근거"></td>
<td width="60%" valign="top"><img src="docs/assets/readme/approvals.png" alt="승인 대기 화면: 일정마다 이유와 승인·제외 버튼"></td>
</tr>
</table>

*왼쪽: 현지 시각 1월 5일 18:30(미국 서부)을 한국시간 1월 6일 11:30으로 바꿔 등록했다. 시연 데이터 화면, 2026-12-02 촬영.*

[uv](https://docs.astral.sh/uv/)를 설치하고 저장소 폴더에서 실행한다. 

```bash
uv run python scripts/assistant_app.py serve --demo
```

브라우저가 안 열리면 `http://127.0.0.1:8765/`로 접속한다. 끝낼 때는 `Ctrl+C`를 누른다.

| 하고 싶은 것             | 명령 끝부분                                      | API 키                |
| ------------------------ | ------------------------------------------------ | --------------------- |
| 가상 데이터로 둘러보기   | `serve --demo`                                 | 필요 없음             |
| 따로 받은 시연 일정 보기 | `serve --data-dir .assistant/live-calendar-v3` | 보기만 하면 필요 없음 |
| 실제 웹에서 일정 찾기    | `serve`                                        | 필요함, 비용 발생     |

시연 일정은 저장소에 없다. 받은 `live-calendar-v3` 폴더를 `.assistant/` 안에 넣는다. 자세한 설명은 [앱 안내](src/assistant/README.md)에 있다.

## 하네스 실행하기

```bash
uv sync --python 3.12
uv run pytest -q                       # 오프라인 테스트(모델·웹 호출 없음)
cp .env.example .env                   # 키 두 개를 채워 넣기(커밋되지 않음)
```

`.env`에는 모델 API 키(기본 `MISTRAL_API_KEY`)와 웹 검색용 `TAVILY_API_KEY`를 넣는다.

**1) 주장 3개로 시험하기.** 아래 명령은 모델과 Tavily를 호출해 비용이 든다(DeepSeek 기준 몇 센트). `--dry-run`을 붙이면 호출 없이 계획만 보여 준다.

```bash
uv run python scripts/run_task_a.py run --exp-id my-test --arms C2W --claims FC001,FC002,FC003 \
    --harness-v3 --block-self-citation --max-external-calls 25 --max-tool-calls 32 --max-turns 40
uv run python scripts/run_task_a.py score --exp-id my-test      # results/my-test/summary.md
```

**2) 50개 전체.** `--claims`를 뺀다. 조건과 옵션은 [실험 안내](experiments/README.md)에 있다.

**3) 내 주장 하나 검증하기(Claude Code).** 저장소의 [.mcp.json](.mcp.json)이 하네스를 웹 검색 모드로 붙인다. Claude Code를 이 폴더에서 열고 "이 주장 검증해 줘: …"라고 하면, `submit_claim`으로 시작해 근거를 찾고 판정한다. 기록은 `results/raw/dev-interactive/`(Git 제외)에 쌓인다. 이 모드는 저장소의 정답 파일을 에이전트가 읽을 수 있으므로 실험에는 쓰지 않는다.

## 파일 안내

| 위치                                                                                               | 내용                                    |
| -------------------------------------------------------------------------------------------------- | --------------------------------------- |
| [docs/research/fact_checking/final-20261125/](docs/research/fact_checking/final-20261125/README.md) | 기말 실험 보고서와 PDF, 상충 근거 실험  |
| [data/](data/README.md)                                                                             | 평가데이터 50개와 만드는 방법           |
| [results/](results/README.md)                                                                       | 실험 결과(exp-001~025 중 올린 것)       |
| [experiments/](experiments/README.md)                                                               | 실행 방법, 조건, 예산, 추가 실험 데이터 |
| [src/task_a/](src/README.md)                                                                        | 하네스 서버, 도구, 검사, 채점기         |
| [src/assistant/](src/assistant/README.md)                                                           | 달력 앱                                 |
| [skills/](skills/factcheck-mission-agent/SKILL.md)                                                  | 에이전트에게 주는 검증 지침(Skill)      |
| [missions/](missions/README.md)                                                                     | 후속 결과물(`.ics`, `.md`) 규칙     |
| [tests/](tests/)                                                                                    | 모델·웹 호출 없는 테스트               |
| [docs/decisions/](docs/decisions/README.md) · [docs/research/](docs/research/README.md)             | 결정 기록, 조사·설계 문서              |

## 이전 팀 자료

<details>
<summary>기말 실험 전에 만든 조사·발표·논의 기록 펼치기</summary>

기말 실험 전에 만든 조사·발표·논의 기록이다. 당시 내용 그대로 보존한다.

- **[여수 팩트체크 파일럿 · 11월 23일 팀 검토안](docs/research/fact_checking/pilot-20261123/README.md)** · 헌수 님의 구현과 50건 자료, 한 사건의 44회 판정, 검색 개시와 오도 근거 기각을 분리하는 후속 제안
- **[평가지표 질의응답 · 산식과 근거](docs/research/fact_checking/midterm-20261103/ready-20261105/평가지표_질의응답_산식과근거.html)** · [GitHub에서 읽는 MD](docs/research/fact_checking/midterm-20261103/ready-20261105/평가지표_질의응답_산식과근거.md) · 40개 질문과 가상 채점 예시
- **[11월 5일 최신 발표 묶음](docs/research/fact_checking/midterm-20261103/ready-20261105/README.md)** · 표지 포함 18장 PPTX · 대본 HTML · 질의 대응 · 31편 실험 비교표
- **[발표 PDF 순서로 읽는 논문별 절별 해설](docs/research/fact_checking/midterm-20261103/readings/README.md)** · 발표 32편과 보충 4편을 한국어로 읽는다. 각 슬라이드에서 인용한 논문의 해당 절과 원문 페이지로 바로 이동할 수 있다.
- **[중간 발표·팀 논의 묶음 · 11월 4일](docs/research/fact_checking/midterm-20261103/README.md)** · [편집 가능한 PPTX 18장](docs/research/fact_checking/midterm-20261103/NLP_Team5_Midterm_18slides.pptx) · [C0/C1/C2·연구 방향·Task 정리](docs/research/fact_checking/midterm-20261103/팀논의_연구방향과_Task.md) · [발표 논문 32편 읽기 지도](docs/research/fact_checking/midterm-20261103/발표논문_읽기지도.md)
- **[팩트체크 연구 가이드 · 11월 3일](docs/research/fact_checking/knowledge-revision/README.md)** · [논문 업데이트 6편과 전체 31편 원문](docs/research/fact_checking/knowledge-revision/논문_업데이트와_원문.md) · [Task와 문헌 슬라이드 16장](docs/research/fact_checking/knowledge-revision/Team5_Slides_EN.md)
- **[세 사람을 위한 초기 주제 비교 안내](docs/research/fact_checking/team_guide/README.md)**: Task 6개·평가 50개 설계·진짜/가짜 주장과 근거의 4조합
- **[팀공유 HTML](docs/research/fact_checking/team_guide/팀공유.html)** · [GitHub에서 바로 읽기](docs/research/fact_checking/team_guide/팀공유.md): 논문 28편 소개·태스크 비교·전체 자료실
- **[전체 111편 원문 목록](docs/research/fact_checking/team_guide/원문_다운로드_현황.md)**: PDF 90편 포함, 21편은 공식 원문 경로 제공
- [문서 작성 지침](docs/documentation-guidelines.md): 처음 읽는 팀원에게 구체적인 Task·논문·평가를 연결하는 방식
- [팩트체크 Agent 구상](docs/research/fact_checking/README.md): 합의한 큰 틀과 3개 track·6개 연구 질문 후보
- [문헌 지도](docs/research/fact_checking/literature.md): 논문 34편·학위논문 1편, 확인 범위와 우리 실험 연결
- [평가 설계](docs/research/fact_checking/evaluation.md): 50개 구성안·강한 기준선·판정/근거/비용·누출 통제
- [RSS/API·도구 후보](docs/research/fact_checking/tools.md): 공식 자료 확인, 도구 역할·이용조건·실패 처리
- [큰 방향 합의 기록](docs/decisions/001-fact-checking-direction.md): 확정한 것과 아직 정하지 않은 것
- [이전 주제 후보집](docs/research/candidates.md) · [구조화된 후보 원자료](docs/research/candidates.json) · [HTML Research Atlas](docs/research/research_catalog.html) · [추가 조사 기록](docs/research/update_20261023.md)
- 이전 탐색 기록: [Agent 업무 7가지](docs/research/agent_tasks_20261023.md) · [강화학습·멀티모달 6가지](docs/research/rl_multimodal_20261023.md) · [멀티모달 비교 설계](docs/research/multimodal_comparison.md)

</details>

## 원칙

- 참조 판정(`data/task_a/gold.jsonl`, `evidence.jsonl`, `evaluation_cases.md`)은 채점기만 읽는다. 하네스 서버는 이 파일들을 주장 입력이나 자료집으로 받지 않는다. API 모델에는 파일 도구가 없고, Claude 실행은 저장소 밖 작업 폴더에서 MCP 도구만 허용한다. 남은 한계는 [실험 안내](experiments/README.md#범위와-한계)와 [보고서 §11](docs/research/fact_checking/final-20261125/README.md)에 있다.
- 논문 수치, 설계 제안, 우리가 관찰한 결과를 구분해서 쓴다. 결과를 지어내지 않는다.
- API 키, 개인정보, 권한 없는 원문·PDF, 원본 로그는 올리지 않는다.
- main 직접 수정 대신 branch → PR로 작업한다. [협업 안내](CONTRIBUTING.md) · [Agent 지침](AGENTS.md)
