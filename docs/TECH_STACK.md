# Технологический стек

| Слой | Реализация | Где проверить |
|---|---|---|
| Backend | Python 3.12, FastAPI, Uvicorn, Pydantic v2 и pydantic-settings. Один рабочий процесс на локальный индекс. | [pyproject.toml](../backend/pyproject.toml) · [uv.lock](../backend/uv.lock) |
| Frontend | React 19, TypeScript, Vite 8 и React Router. Стили в CSS проекта, иконки в компоненте Icon, запросы через Fetch API. Node.js ветки 22 от 22.12 или 24. | [package.json](../frontend/package.json) · [Стили](../frontend/src/style.css) |
| Gemini и разбор | Официальный Google GenAI SDK, HTTPX, PyMuPDF для PDF, Beautiful Soup для HTML, markdown-it-py для Markdown. TXT читается как UTF-8. | [Зависимости backend](../backend/pyproject.toml) · [Парсер](../backend/app/services/parser.py) |
| Хранение | SQLite для документов, стадий обработки и активных ревизий. Qdrant Local для векторов и payload. Исходники и обработанные артефакты лежат в локальных каталогах. | [Модель данных](DATABASE.md) |
| Запуск | Vite проксирует API при разработке. В локальном Compose Nginx обслуживает сборку React и передаёт запросы FastAPI. Каталог данных подключается как bind mount. | [Compose](../compose.yaml) · [Nginx](../docker/nginx.conf) |
| Проверки | pytest, Playwright и TypeScript. Dockerfile фиксируют версии базовых образов. | [Тестирование](TESTING.md) · [Образ backend](../docker/backend.Dockerfile) · [Образ frontend](../docker/frontend.Dockerfile) |

Конфигурация выпуска использует Gemini `gemini-3.5-flash-lite` для генерации и `gemini-embedding-001` для эмбеддингов размерности 768. Модель и размерность векторного пространства должны совпадать с параметрами сохранённого индекса. [Настройки](../.env.example) · [Архитектура](ARCHITECTURE.md)
