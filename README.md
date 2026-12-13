# Margulan Assistant

Независимый проект для хакатона по заданию DevFest Pavlodar 2025. Цель проекта — RAG по разрешённым документам Margulan University. Сейчас доступны страница состояния API и локальное хранилище.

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

Откройте [страницу состояния](http://127.0.0.1:5173/). React запрашивает `/api/v1/health` через Vite на том же origin. Для запроса напрямую к FastAPI выполните `Invoke-RestMethod http://127.0.0.1:8000/api/v1/health`.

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

## Конфигурация и проверки

Для настройки скопируйте `.env.example` в `.env` в корне репозитория. Backend разрешает относительные пути данных относительно корня репозитория независимо от текущей папки. Для локального health достаточно настроек по умолчанию.

```powershell
Set-Location backend
uv run --locked python -m pytest -q
uv run --locked python -m app.smoke_gemini
```

Для live smoke добавьте реальный `GEMINI_API_KEY` в корневой `.env`. Скрипт проверяет обычную генерацию, ответ по JSON Schema и векторы заданной размерности с обоими retrieval task types. При отсутствии ключа он выводит `BLOCKED` и завершается с кодом 2. В health поле `gemini_configured` показывает наличие ключа. Доступность моделей и квота проверяются отдельным live smoke. Корневой `.env` игнорируется Git, `GEMINI_API_KEY` и `OPERATOR_TOKEN` предназначены для backend. [Structured outputs Gemini](https://ai.google.dev/gemini-api/docs/structured-output) · [Эмбеддинги Gemini](https://ai.google.dev/gemini-api/docs/embeddings)

Сборка и строгая проверка TypeScript из папки `frontend`.

```powershell
npm.cmd ci
npm.cmd run build
```

## Документы проекта

- [Исходное ТЗ](docs/TASK.md), [спецификация](docs/SPECIFICATION.md) и [архитектура](docs/ARCHITECTURE.md).
- [OpenAPI](docs/openapi.yaml), [схема SQLite](contracts/schema.sql) и [типы TypeScript](contracts/api-types.ts).
- [План реализации](docs/IMPLEMENTATION_PLAN.md) и [результаты проверок](docs/IMPLEMENTATION_STATUS.md).
- [UX-макет](prototype/prototype.html) и [кандидаты на включение в корпус](data/sources.json). Перед индексацией требуется проверить права, редакции и допустимость передачи документов в Gemini.
