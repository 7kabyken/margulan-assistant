# UX/UI — реализация React

Reference: `prototype/prototype.html`, desktop.png, knowledge.png, mobile.png. Это автономный макет, все ответы/цитаты/score в нём демонстрационные. Не переносить mock data в production. Независимый проект, без официальной айдентики и утверждений о партнёрстве.

Две страницы: `/` Assistant, `/knowledge` Knowledge Base. Desktop: sidebar 248px, чат, evidence panel ~290px; mobile: collapsible sidebar, источники под ответом или drawer. Светлый стиль, system UI, primary #4F46E5, primary-soft #EEEDFF, bg #F6F7FB, surface #FFFFFF, fg #20243A, muted #677087, border #E2E5EE, success #16745B, warning #92601D, error #9B2C2C. Размер текста 15–16px, заголовки 28–30/18–20px, secondary 12–13px, radius 8–16px, spacing 4px. Контраст, labels, focus, keyboard, aria-live для статуса, mobile 390px без overflow.

Chat: welcome prompts, question/composer, loading (не имитировать этапы без данных), answer/partial/clarification/insufficient/conflicting, API errors и retry. Render claims с clickable evidence IDs и backend answer без дублирования фактов; citation открывает quote, doc title, physical PDF page, clause, version/temporal status, URL. Ссылки безопасные, target blank с rel=noopener noreferrer. React state для history (≤8 messages, 2000 chars each), не отправлять системные инструкции или предыдущие claims как evidence. ChatResponse types from contracts. No unsafe HTML injection.

Student Journey (P1): action_plan с ordered steps, conditions, deadline/department/documents только если известны, evidence links для каждого. Checkbox progress per answer в localStorage (без PII и токенов). Clarification может инициировать следующий запрос с историей. Если расширение не готово — не показывать fake plan.

Knowledge: operator token вводится локально в текущей сессии (memory, не в build и не в persistent storage). GET documents, POST multipart file/title/category/source_url/rights/version/dates. Список готовых и неготовых, реальные счётчики, опрос detail 1–2s до ready/failed; cancel poll on unmount, handle errors. Не показывать придуманный процент загрузки/индексации. Не отправлять документ без явного подтверждения rights. Не обещать OCR. DELETE optional P1 с подтверждением. Ссылки только разрешённые.

Inspector (P1): include_debug=true с операторским токеном, показ реального search_query, candidate/context top-k, threshold, scores (-1..1), reasons, selected context, validation results, semantic check (not_run/passed/failed), timings. Для эксперимента /search per-request override, отдельный от уже выданного ответа; не пересчитывать и не выдавать старый answer за новый. Не показывать chain-of-thought. Реальная диагностика, не симуляция.

## API mapping
Chat, claims, evidence, sources, action_plan, debug — POST /chat; list/upload/detail/file — /documents; retrieval tests — /search; health — /health. Полный контракт openapi.yaml. Frontend build strict TS, тест основных пользовательских сценариев и ошибок; responsive screenshot при наличии Playwright. Проверить клик на source, token denied, polling, no context, timeout, reload, mobile keyboard.
