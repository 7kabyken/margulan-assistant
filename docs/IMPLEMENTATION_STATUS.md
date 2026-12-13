# Статус реализации

| Этап | Статус | Результат |
|---|---|---|
| M1 | DONE | FastAPI, React, настройки, lockfiles, health и Vite proxy проверены. Live Gemini учитывается отдельно. |
| Live Gemini smoke | BLOCKED | Корневой `.env` отсутствует, `GEMINI_API_KEY` в окружении не задан. Скрипт завершился с кодом 2. Доступность моделей и квота не проверены. |
| D1 | BLOCKED | В реестре 7 кандидатов. Локального разрешённого корпуса нет, права и редакции требуют проверки. |
| M2–M11 | NOT_STARTED | Следующий этап M2. |
| A01–A09 | NOT_RUN | Полная приёмка проекта ещё не проводилась. M1 проверяет подключение React к FastAPI и воспроизводимую сборку. |

## M1 · 13 декабря 2026

- `backend/` — FastAPI с `/api/v1/health`, корневым `.env`, проверками SQLite и Qdrant Local, отдельным Gemini smoke и Python lockfile. В чистом окружении health проверяет локальные движки в памяти. Публичный контракт OpenAPI и каноническая схема SQLite сохранены.
- `frontend/` — React и строгий TypeScript, экран статуса API с повторным запросом, Vite proxy, копия контрактных типов и npm lockfile. Экран отображает ответ FastAPI.
- `.env.example`, `.gitignore`, `README.md` — серверные секреты, игнорирование локального SQLite journal и команды запуска.

### Проверки

| Команда или сценарий | Фактический результат |
|---|---|
| `uv sync --locked --python /usr/local/bin/python` в `python:3.12-slim` | PASS. Python 3.12.16 и uv 0.13.15. Windows разрешила установку зависимостей, но политика управления приложениями заблокировала запуск `.venv\Scripts\python.exe` и загрузку DLL установленного Python 3.12. Backend проверен в одноразовом Linux-контейнере с тем же lockfile. |
| `uv run --locked python -m pytest -q -p no:cacheprovider` | PASS, 5 тестов. SQLite и Qdrant Local проверены с реальными локальными клиентами. Проверены HTTP 200/503, счётчик готовых документов, отсутствие секретов в ответе и OpenAPI, разрешение путей независимо от рабочего каталога. |
| `uv run --locked python -m app.smoke_gemini` | BLOCKED, код 2 с сообщением об отсутствующем ключе. Внешних вызовов Gemini не было. |
| `npm.cmd ci`, `npm.cmd run build` | PASS. Node.js 24.21.0 и npm 11.19.0. Строгая проверка TypeScript и сборка Vite прошли. |
| `uv run --locked uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1` в контейнере с пробросом на `127.0.0.1:8000`, `npm.cmd run dev` на Windows | PASS. Прямой HTTP-запрос и запрос через Vite вернули одинаковый ответ 200: `status=ok`, `sqlite=ok`, `qdrant=ok`, `gemini_configured=false`, `ready_documents=0`. |
| Chrome через Playwright, ширина 390 px | PASS. Страница показала реальный HTTP 200 и данные API без горизонтальной прокрутки. Проверены отображение при прерывании запроса в тесте и успешный повторный запрос к живому API. |
| `git check-ignore`, `git ls-files`, поиск тестовых маркеров в `frontend/src` и `frontend/dist` после сборки | PASS. Git игнорирует `.env`, локальные хранилища по умолчанию и сборку. Локальные файлы с секретами отсутствуют в индексе Git. Подставленные значения `GEMINI_API_KEY`, `OPERATOR_TOKEN` и `VITE_M1_CHECK` в клиентских файлах не обнаружены. |

Следующий шаг по плану — M2: постоянное хранение, fingerprint индекса и авторизация операций. Live smoke повторить после настройки `GEMINI_API_KEY` в локальном `.env`. Для D1 требуется первый реальный проверенный документ с разрешённой обработкой и показом отрывков.
