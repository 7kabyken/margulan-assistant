# Development backlog — 24h

> Исходный план этапов. Выполнение и результаты проверок зафиксированы в [журнале реализации](IMPLEMENTATION_STATUS.md).

Time windows are elapsed hackathon hours, not estimates of Codex runtime. Parallel work assumes multiple participants; team size not confirmed. If one developer/agent, prioritize P0 vertical slice and merge M2–M6 in order. Do not extend scope. Start with one real authorized document; scale only after end-to-end success. Data gate and API key checks start immediately in parallel. All tasks require test output and status log; never mark live as passed with mocks.

| ID | Priority / window | Dependency | Deliverable + exit gate |
|---|---|---|---|
| M1 | P0 / 0–2h | none | Repo scaffold FastAPI/React; dependency lockfiles, config, local health, Vite proxy, README. Real generation/embedding/structured-output smoke if key present; otherwise BLOCKED. pytest + TS build. |
| D1 | P0 / 0–4h | team/operator | Collect authorized KB docs, verify rights/versions, download and hash; data gate; label first test questions. Do not use hold docs. |
| M2 | P0 / 2–4h | M1 | SQLite migration and repository, file store, Qdrant Local collection and config fingerprint, singleton lifespan, auth. Test persistence, ready revision filtering and invalid config. |
| M3 | P0 / 2–5h | M1 | Gemini SDK adapter, async calls, structured output models, document/query embeddings and retries, finite/size checks; mocked tests + live smoke. |
| M4 | P0 / 4–7h | M2,M3,D1 live | Upload/parse/normalize/chunk/summarize/embed/upsert/status, bounded task queue, recovery. Real document ready; partial failed records excluded. |
| M5 | P0 / 6–11h | M2,M3,M4 live | Retrieval, ranking, threshold, search API, Context Interpreter, Answer Generator, validator, RAG orchestration; direct/paraphrase/insufficient cases and malformed evidence tests. |
| M6 | P0 / 8–12h | M2–M5 | Complete REST endpoints and uniform errors; OpenAPI/Pydantic/TS match; source file access; debug authorization. API integration tests. |
| M7 | P0 / 3–13h | M1 + contract | React chat + Knowledge Base + Source Explorer using real API; before backend ready use test-only fixtures (never default mock runtime). TS/build + browser checks. |
| M8 | P0 / 12–14h | M4–M7 | Live vertical slice: upload permitted doc -> ready -> query -> source -> no answer; fix contract drift. Restart/persistence. |
| M9 | P1 / 14–17h | M8 green | Student Journey and clarification, Inspector actual debug, optional delete/Kazakh. If core unstable at 14h, skip P1. |
| M10 | P0 / 8–20h | D1 + M5 | Prepare 40 target tests, calibrate Top-K/threshold on dev split, measure holdout/citations/refusals, fix P0; record actual metrics. |
| M11 | P0 / 20–23h | M8,M10 | README/runbook, Docker Compose if stable, demo/presentation or video, traceability, final tests. |
| R | P0 / 23–24h | M11 | Reserve, final smoke, backup recording, submission. |

## Work packages by ownership
If parallel: Backend/infra M1,M2,M6; AI/data M3–M5; frontend M7/M9; data/evaluation D1/M10 + demo. Assign to actual participants; avoid concurrent edits to API contracts without coordination. Codex local should execute one requested stage at a time, can integrate dependent tasks in same workspace. M4/M5 can be implemented with synthetic test fixtures while real data blocked, but acceptance remains blocked. M10 labeling begins before generation done. Prioritize real retrieval calibration and citations over visual extras. Docker not a blocker if local reproducible setup works.

## Demo runbook
1. Show corpus origin and approved sample; upload a fresh permitted document, show ingestion status.
2. Ask direct academic question, then paraphrase. Click actual evidence and original. Show limitations of version.
3. Ask F/FX ambiguous or missed exam (only if source supports), demonstrate conditional response/Student Journey if ready.
4. Ask personal GPA or out-of-scope question; clear refusal. Do not confuse missing facts and provider failure.
5. Show real search parameters/candidates/threshold/ranking, evaluation before/after calibration, metrics counts and measured latency.
6. Explain architecture and scope. Provide prototype + presentation or recorded demo; recording clearly labeled. Prepare fallback recording before final hour.
