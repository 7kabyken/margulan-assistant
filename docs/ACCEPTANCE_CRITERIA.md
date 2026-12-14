# Definition of Done

> Критерии приёмки. Результаты финальной целевой проверки и открытые ограничения приведены в [карточке выпуска](FINAL_RELEASE.md).

P0 is mandatory for delivery; P1 is optional enhancement. The organizer requires real self-collected data, Gemini API, vectorization, RAG, UI, search validation, source links/refusal and working prototype + presentation or demo video. Internal targets not organizer thresholds.

- [ ] A01: Official corpus actually collected, allowed for external processing and excerpts, locally available, checksums/versions/scope recorded; no PII or unauthorized files. Demonstrate ingestion of a permitted document.
- [ ] A02: Live Gemini summary/processing, query/document embeddings, context interpretation and final generation demonstrated. Logs/results without secrets. Model/dimension checked.
- [ ] A03: Real parsed/normalized chunks and metadata, persisted Qdrant index, cosine similarity, Top-K, threshold, ranking, ready/revision filtering; restart works.
- [ ] A04: Real chat response on direct and paraphrased question, multi-evidence if available. All material claims/steps connected to validated quote and actual source. Partial/insufficient and technical errors distinct. Unknown version clearly disclosed.
- [ ] A05: Invalid IDs, quotes, fabricated URLs and unsupported claims rejected. Prompt injection tests pass; no raw instructions from docs followed. Semantic limitations documented.
- [ ] A06: React working with FastAPI, question, answer, fragments and source links visible; document upload/status and loading/error state, mobile usability. Token protection server-side, no API secrets client-side.
- [ ] A07: Evaluation set manually labelled, calibration of Top-K/threshold measured, holdout report, metrics with counts, latency and limitations. No invented numbers.
- [ ] A08: Reproducible local setup, dependency lockfiles, README, `.env.example`, build/tests run; no claims of passing unrun tests. Operator understands how to recover failed ingest.
- [ ] A09: Presentation OR recorded demo explains case and architecture. Demo run includes new permitted file ingestion, search, grounded answer, source click, absent data, actual evaluation. Backup video if internet fails, clearly identified as recording. No mock answer in live app.
- [ ] P1: Student Journey with citations, clarification, Inspector real scores/context/timings, deletion or other planned enhancement, Kazakh tests if enabled.

## Traceability
Gemini roles A02; ingestion/chunking/embeddings/store A01–A03; cosine/top-k/threshold/ranking A03/A07; data-only/sources/absence A04/A05; own data + UI A01/A06; technical correctness/retrieval/transparency/usefulness/UX A02–A07; 24h deliverables A08/A09. Do not call project complete if live gates are blocked.
