# Стартовый запрос для Codex

Ты реализуешь Margulan Assistant — 24-часовой хакатонный проект по заданию DevFest Pavlodar 2025. Работай в текущем репозитории. Прочитай AGENTS.md, README.md, docs/TASK.md, docs/SPECIFICATION.md, docs/TECH_STACK.md, docs/ARCHITECTURE.md, docs/RAG_PIPELINE.md, docs/DATABASE.md, docs/openapi.yaml, contracts/schema.sql, contracts/api-types.ts, docs/IMPLEMENTATION_PLAN.md, docs/TESTING.md и docs/ACCEPTANCE_CRITERIA.md; UI reference находится в prototype/. Не расширяй проект и не меняй утверждённый FastAPI + React + Gemini + Qdrant Local + SQLite.

Сейчас выполни только этап M1 (инициализация и smoke checks) из IMPLEMENTATION_PLAN.md. Проверь состояние репозитория и доступные инструменты, создай минимальный backend/frontend scaffold, зависимости и lockfiles, конфигурацию, .gitignore, /api/v1/health и рабочий запрос из React. Проверь, что API-ключ и токен оператора не попадают во frontend или Git. Не добавляй фиктивные ответы ассистента. Если нет реального ключа, пометь live smoke BLOCKED; не проси передать секрет в чат, используй локальный .env. Если нет документов, не выдумывай корпус.

Запусти доступные тесты и сборку, исправь ошибки, обнови docs/IMPLEMENTATION_STATUS.md и README с фактическими командами. В отчёте перечисли изменённые файлы, проверки и результаты, блокеры, остаток задач. Не начинай M2 до завершения этой задачи. Не делай push/deploy без отдельного поручения.

Для следующих этапов: «Прочитай AGENTS.md и docs/IMPLEMENTATION_STATUS.md. Выполни следующий незавершённый этап из docs/IMPLEMENTATION_PLAN.md, включая его критерии приёмки. Запусти тесты, зафиксируй результат и блокеры. Не расширяй scope».
