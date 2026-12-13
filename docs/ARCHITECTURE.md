# Системная архитектура

```mermaid
flowchart TD
  UI[React: Chat / Sources / Knowledge] --> API[FastAPI /api/v1]
  API --> IG[Ingestion Service]
  API --> RAG[RAG Service]
  IG --> P[Parser / Normalizer / Chunker]
  P --> G[Gemini Processing + Embeddings]
  G --> Q[(Qdrant Local)]
  IG --> S[(SQLite + Files)]
  RAG --> E[Gemini Query Embedding]
  E --> RET[Retrieval / Ranking]
  RET --> Q
  RET --> S
  RET --> I[Gemini Context Interpreter]
  I --> V[Evidence Validation]
  V --> A[Gemini Answer Generator]
  A --> F[Final Validation / Response Builder]
  F --> UI
```

Один процесс backend и один экземпляр каждого клиента через lifespan. RAG и ingestion — логические модули одного приложения. `app/api/{chat,documents,search,health}.py`, `core/{config,exceptions,logging}.py`, `schemas/`, `services/{gemini,parser,chunking,embeddings,ingestion,retrieval,interpreter,generator,validator,rag}.py`, `repositories/{documents,vectors}.py`, `prompts/`, `tests/`. Frontend: `src/pages`, `components/{chat,sources,journey,inspector,documents,layout}`, `hooks`, `services/api.ts`, `types/api.ts`. Допустимо объединять мелкие файлы. Не создавать пустые абстракции ради структуры.

## Runtime
- FastAPI REST `/api/v1`; Vite proxy `/api` и Nginx proxy в сборке. CORS только нужным origins. Один worker Qdrant Local. Путь данных разрешать относительно корня репозитория либо абсолютный; README указывает единое правило, не создавать отдельные базы при смене cwd.
- Ingestion: bounded queue/один consumer, HTTP 202 после сохранения файла и записи. SQLite transitions. На старте interrupted jobs -> failed с кодом и очисткой/изоляцией векторов. При ошибке не публиковать неполный индекс. На завершении lifespan корректно закрыть ресурсы.
- Асинхронные Gemini запросы, ограниченный timeout/retry/backoff; не повторять неверные ключи/невалидные запросы. Учитывать `Retry-After`. Синхронные блокирующие операции вне event loop. SQLite connection per operation/thread, WAL. Qdrant Local access в одном выделенном исполнителе, не открывать из CLI одновременно с сервером.
- Debug trace собирается сервером; не публикует секреты, скрытые рассуждения модели, лишние личные данные. Пропущенные этапы не выдавать за выполненные. Health проверяет локальные зависимости, `gemini_configured` — только конфигурацию, не live probe.
- Операторский токен fail closed (если не задан, закрыть операции), сравнение constant-time, не логировать. В `include_debug=true` без токена вернуть 401. HTTP-ссылки валидировать, исключить `javascript:` и небезопасные URI; файлы безопасный storage_key, размер ограничивать во время загрузки; HTML показывать только как безопасный текст/attachment, не выполнять скрипты. Не запрашивать пользовательские URL сервером. React выводит текст без небезопасного HTML. В публичном режиме ограничить rate, HTTPS и загрузки. Секреты и данные не отправлять в логи.

## ADR
Custom RAG вместо LangChain/LlamaIndex; SQLite — источник истины; Qdrant — производный индекс; два генеративных вызова (интерпретация/генерация) и один embedding на типичный запрос; дополнительная семантическая верификация при необходимости. Structured output не гарантирует правдивость. Student Journey — часть ответа, Inspector — debug, evaluation — отдельный скрипт через API. Контракт OpenAPI v1 с 8 операциями, DELETE P1. История ограничена и не является источником знаний.
