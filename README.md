# Margulan Assistant

Независимый проект для хакатона по заданию DevFest Pavlodar 2025. React-интерфейс включает чат по разрешённому корпусу Margulan University, просмотр доказательств и операторскую базу знаний. FastAPI обслуживает поиск по корпусу, ответы через Gemini и обработку документов.

## Локальный запуск

Нужны Python 3.12, [uv](https://docs.astral.sh/uv/getting-started/installation/) и Node.js 22.12+ или 24 с npm. Команды ниже рассчитаны на PowerShell. При запуске в другом терминале используйте `npm` вместо `npm.cmd`.

В первом терминале из корня репозитория запустите backend.

```powershell
Set-Location backend
uv sync --locked --python 3.12
uv run --locked uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

Во втором терминале из корня репозитория запустите frontend.

```powershell
Set-Location frontend
npm.cmd ci
npm.cmd run dev
```

Откройте [ассистент](http://127.0.0.1:5173/) для вопросов по корпусу и [базу знаний](http://127.0.0.1:5173/knowledge) для работы с документами. Vite проксирует `/api/v1` на FastAPI. Для отдельной проверки backend выполните `Invoke-RestMethod http://127.0.0.1:8000/api/v1/health`.

В чате Enter отправляет вопрос, Shift+Enter добавляет строку. Ответы с доказательствами открывают точную цитату, метаданные, полный индексированный фрагмент и ссылку на первоисточник. Кнопка «Остановить ожидание» прерывает ожидание в браузере. Сервер может продолжить обработку.

На странице базы знаний введите токен из локальной конфигурации backend. Интерфейс держит токен в памяти до обновления страницы или закрытия доступа. После принятия файла интерфейс запрашивает статус каждые 1,5 секунды, пока открыт документ и идёт обработка. Файл и метаданные должны соответствовать утверждённой записи в реестре корпуса.

При первом запуске backend применяет миграцию SQLite и создаёт коллекцию Qdrant Local. Хранилища по умолчанию находятся в `data/margulan.db` и `data/qdrant/`. Исходные файлы сохраняются в `data/raw/` при первой записи. Health возвращает число разрешённых документов в статусе `ready` и HTTP 503 с тем же форматом `Health` при отказе SQLite или Qdrant. Запускайте один backend для одного пути Qdrant Local.

При запуске backend сверяет модель эмбеддингов, размерность и cosine с конфигурацией сохранённой коллекции. Если индекс несовместим или у коллекции нет отпечатка модели, health покажет `qdrant: error`. Для работы с существующим индексом восстановите исходную конфигурацию. Смена модели или размерности требует явной переиндексации корпуса в совместимую коллекцию. [Конфигурация коллекций Qdrant](https://api.qdrant.tech/api-reference/collections/create-collection)

Если политика Windows блокирует запуск `.venv\Scripts\python.exe` или загрузку DLL Python 3.12, команды ниже запускают тесты и API через Docker Desktop. Выполните их из корня репозитория, frontend запустите отдельно по инструкции выше.

```powershell
$runBackend = 'set -eu; python -m pip install --quiet uv==0.13.15; uv sync --locked --python /usr/local/bin/python; uv run --locked python -m pytest -q -p no:cacheprovider; exec uv run --locked uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1'
docker run --rm --publish 127.0.0.1:8000:8000 `
  --mount "type=bind,source=$PWD,target=/workspace" `
  --workdir /workspace/backend --env UV_PROJECT_ENVIRONMENT=/tmp/margulan-venv `
  --env PYTHONDONTWRITEBYTECODE=1 python:3.12-slim sh -c $runBackend
```

## REST API

После запуска backend откройте [Swagger UI](http://127.0.0.1:8000/docs) или [OpenAPI JSON](http://127.0.0.1:8000/openapi.json). Контракт хранится в [docs/openapi.yaml](docs/openapi.yaml).

| Маршрут под `/api/v1` | Доступ и результат |
|---|---|
| `GET /health` | Публичная проверка SQLite и Qdrant со счётчиком `ready_documents`. |
| `POST /chat` | Публичный чат по корпусу. Для `include_debug: true` требуется операторский токен. Недостаточно данных — HTTP 200 со статусом `insufficient_context`. |
| `POST /search` | Операторский поиск с cosine score, выбранными фрагментами и причинами отбора. Принимает `query`, необязательные `candidate_top_k`, `context_top_k` и `threshold`. Использует Gemini для эмбеддинга запроса. |
| `GET /documents`, `GET /documents/{id}` | Операторский список и текущий статус загрузки. |
| `POST /documents` | Операторская multipart-загрузка. HTTP 202 возвращает сохранённый документ в статусе `uploaded`. |
| `GET /documents/{id}/file` | Публичная выдача готового оригинала при действующем разрешении в записи документа и реестре. HTML, Markdown и TXT отдаются как вложения. |
| `DELETE /documents/{id}` | Операторское удаление записи, точек и локальных артефактов. Документ выводится из поиска перед очисткой. |

Задайте `OPERATOR_TOKEN` в корневом `.env`, перезапустите backend и передавайте токен в заголовке `X-Operator-Token`. В Swagger его можно ввести через **Authorize**. При пустом токене операторские маршруты закрыты. Ошибки API содержат `request_id`, `code`, `message` и `retryable`. Публичный запуск требует HTTPS и ограничения запросов.

Для загрузки отправьте `file`, `title`, `category`, `processing_authorized=true` и `source_url` либо разрешённый `share_original=true`. Файл PDF, TXT, Markdown или HTML должен быть не больше 20 МиБ. Сервер находит утверждённую запись по SHA‑256. Переданные поля должны совпадать с её метаданными. Права на выдачу оригинала берутся из реестра. Подробнее в [политике допуска корпуса](docs/CORPUS_POLICY.md).

Один worker обрабатывает до четырёх ожидающих заданий. При заполнении очереди API возвращает 503 с `retryable: true`. После 202 опрашивайте `GET /documents/{id}` до `ready` или `failed`. При остановке workerу даётся до 10 секунд на завершение очереди. Прерванные задания получают `failed` с кодом `interrupted`, в том числе при восстановлении после аварийной остановки.

## Конфигурация и проверки

Для настройки скопируйте `.env.example` в `.env` в корне репозитория. Backend разрешает относительные пути данных относительно корня репозитория независимо от текущей папки. Для локального health достаточно настроек по умолчанию.

```powershell
Set-Location backend
uv run --locked python -m pytest -q
uv run --locked python -m app.smoke_gemini
```

Для live smoke добавьте реальный `GEMINI_API_KEY` в корневой `.env`. Скрипт проверяет метаданные обеих моделей, текстовую генерацию, ответ по JSON Schema, суммаризацию и оба типа эмбеддингов на коротких тестовых текстах. При отсутствии ключа он выводит `BLOCKED` и завершается с кодом 2. Успешные вызовы подтверждают доступность проверенных операций для конкретного проекта. Численные лимиты видны в Google AI Studio. В health поле `gemini_configured` показывает только наличие ключа. Корневой `.env` игнорируется Git. [Structured outputs Gemini](https://ai.google.dev/gemini-api/docs/structured-output) · [Квоты Gemini API](https://ai.google.dev/gemini-api/docs/rate-limits)

Если проверки выполняются в Docker из-за ограничения Windows, замените финальную команду `exec uv run --locked uvicorn ...` в `$runBackend` на `exec uv run --locked python -m app.smoke_gemini`. Корневой `.env` читается из подключённой папки репозитория.

Backend создаёт один асинхронный адаптер Gemini на время работы FastAPI. `API_TIMEOUT_SECONDS` ограничивает суммарное время одного обращения к SDK с повторами и паузами. `API_MAX_RETRIES` задаёт число дополнительных попыток при временных сбоях, включая HTTP 429. Если срок из `Retry-After` выходит за бюджет, адаптер возвращает ошибку. В ошибку входят служебный код и HTTP-статус провайдера.

Адаптер суммаризации принимает до 64 000 байт UTF-8, а CLI группирует разделы порциями до 24 000 байт. `embed_documents` отправляет до восьми текстов за запрос, `embed_query` — один. Локальный предел 2 000 байт UTF-8 на вход эмбеддинга используется как консервативное ограничение для модели с лимитом 2 048 токенов. Эмбеддинги обоих типов используют одну модель и размерность 768, возвращаются после проверки и L2-нормализации. Смена модели эмбеддингов требует отдельного согласования и переиндексации. [Лимиты Gemini Embedding](https://ai.google.dev/gemini-api/docs/models/gemini-embedding-001) · [Типы задач эмбеддингов](https://ai.google.dev/gemini-api/docs/embeddings#supported-task-types)

Проверка TypeScript, production-сборка и браузерные тесты из папки `frontend`.

```powershell
npm.cmd ci
npm.cmd run typecheck
npm.cmd run build
npx.cmd playwright install chromium --only-shell
npm.cmd test
```

Автотесты Playwright подменяют ответы API через маршруты тестового браузера. Для запуска тестов достаточно Node.js и Chromium. Обычный dev-запуск использует запущенный FastAPI. Для раздачи `frontend/dist` настройте `/api/v1` на FastAPI на том же origin и отдачу `index.html` при прямом открытии клиентского маршрута `/knowledge`.

## Индексация корпуса

Остановите backend перед запуском CLI. FastAPI и CLI используют общий межпроцессный замок на пути Qdrant Local. CLI читает допуск, официальную ссылку и SHA-256 из `data/sources.json`. Для запуска нужны исходный файл по `local_path` и `GEMINI_API_KEY` в корневом `.env`.

```powershell
Set-Location backend
uv sync --locked --python 3.12
uv run --locked python -m app.ingest run KB-009
uv run --locked python -m app.ingest verify KB-009
```

Для Windows с ограничением запуска Python используйте Docker Desktop. Из корня репозитория запустите приведённый выше `docker run` с командой `exec uv run --locked python -m app.ingest run KB-009` в конце `$runBackend`. Для проверки после перезапуска повторите запуск с `app.ingest verify KB-009`. Используйте один и тот же каталог данных и среду запуска для сохранённого Qdrant Local.

`run` обрабатывает ID последовательно, прекращает запуск следующих при ошибке и выводит JSON-отчёт. `--api-interval` задаёт минимальную паузу между вызовами Gemini. По умолчанию это 4 секунды. `verify` работает локально, сверяет хеш оригинала, активную ревизию, точный набор векторов и фильтр Qdrant. Повторный `run` для проверенной ревизии переиспользует индекс. При прерывании незавершённая ревизия исключается из поиска и очищается на следующем старте. Флаг `indexed` меняется после проверки точки публикации и локального индекса.

Парсер принимает TXT, Markdown, HTML и PDF с извлекаемым текстом. Чанкинг учитывает разделы, пункты, абзацы, предложения и страницы PDF. Размер указывается в оценочных токенах, целевой размер 500, максимум 800, overlap до 80 при вынужденном разбиении длинного блока. Локальный предел в 2 000 байт UTF-8 включает заголовки и часто срабатывает раньше целевого числа токенов. В `data/processed/` сохраняются канонический текст, связь с исходными блоками и отдельные резюме. Поле `text` точек Qdrant содержит канонический текст. [Извлечение текста и таблиц в PyMuPDF](https://pymupdf.readthedocs.io/en/latest/classes/page/index.html)

## Проверка RAG

M5 предоставляет внутренний `RAGService` и операторскую smoke-команду. Остановите backend перед запуском команды с тем же хранилищем Qdrant Local.

```powershell
Set-Location backend
uv run --locked python -m app.smoke_rag
uv run --locked python -m app.smoke_rag --case university
```

В Docker замените заключительную команду в `$runBackend` на `exec uv run --locked python -m app.smoke_rag`. Команда проверяет сохранённый индекс и отправляет фиксированные тестовые вопросы в настроенный Gemini. `--case` можно передать несколько раз. По умолчанию минимальный интервал между HTTP-попытками составляет 4 секунды.

Поиск берёт 10 кандидатов и передаёт до 5 фрагментов с cosine score от 0,65 и общим бюджетом 12 000 байт UTF-8 на фрагменты с метаданными. Порог регулирует отбор для анализа. Достаточность определяет отдельная интерпретация. Сервер проверяет дословные цитаты, вычисляет смещения и собирает ответ только из утверждений, прошедших дополнительную смысловую проверку Gemini. Результат этой проверки остаётся модельной оценкой. Точные совпадения цитат и ссылок проверяются программно.

Локальная диагностика хранит исходный и поисковый запросы, кандидатов, причины отбора, проверенные ссылки, задержки и фактические HTTP-попытки. Операторский `ChatResponse.debug` содержит трассу поиска, статусы проверок и задержки. Счётчики HTTP-попыток доступны в локальной smoke-команде.

## Документы проекта

- [Исходное ТЗ](docs/TASK.md), [спецификация](docs/SPECIFICATION.md) и [архитектура](docs/ARCHITECTURE.md).
- [OpenAPI](docs/openapi.yaml), [схема SQLite](contracts/schema.sql) и [типы TypeScript](contracts/api-types.ts).
- [План реализации](docs/IMPLEMENTATION_PLAN.md) и [результаты проверок](docs/IMPLEMENTATION_STATUS.md).
- [UX-макет](prototype/prototype.html), [реестр корпуса](data/sources.json) и [политика допуска](docs/CORPUS_POLICY.md). Самостоятельные фактографические справки находятся в `data/briefs/`, университетские оригиналы хранятся локально в `data/raw/`.
