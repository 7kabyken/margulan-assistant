# Тестирование и оценка RAG

## Локальные проверки

Из `backend/` с зависимостями из `uv.lock`:

```powershell
uv sync --locked --python 3.12
uv run --locked python -m pytest -q -p no:cacheprovider tests ../evaluation/test_evaluation.py
```

Из `frontend/`:

```powershell
npm.cmd ci
npm.cmd run typecheck
npm.cmd run build
npx.cmd playwright install chromium
npm.cmd test -- --workers=2
```

Для полного браузерного прогона с интеграцией загрузки освободите порт 8000 на тестовой машине и запустите из `backend/` `uv run --locked python tests/serve_browser_fixture.py`. Дождитесь HTTP 200 от `/api/v1/test-only/browser-fixture` на порту 8000. Из `frontend/` задайте `$env:RUN_INGESTION_E2E = '1'` и выполните `npm.cmd test -- --workers=2`. Этот режим использует тестовую подмену Gemini и временные хранилища. [Фикстура](../backend/tests/serve_browser_fixture.py) · [Playwright](../frontend/playwright.config.ts)

Backend-тесты покрывают допуск файлов, парсинг, векторы и ревизии, REST-контракт, операторский доступ, обработку ошибок Gemini, цитаты, сравнительные выводы и экстрактивный ответ. Браузерные тесты проверяют чат, ошибки, источники, Inspector и операторскую базу. [Результат выпуска](FINAL_RELEASE.md) · [Последняя целевая регрессия](EVIDENCE_FIRST_REGRESSION.md)

## Реальный корпус и оценка

Перед ingestion проверьте допуск, редакцию и SHA-256 источников. Для живой проверки используйте отдельную копию индекса и ключ Gemini с действующей квотой. Каждый путь Qdrant Local должен иметь одного владельца. [Политика корпуса](CORPUS_POLICY.md) · [Восстановление](RESTORE_CORPUS.md)

| Прогон | Данные и артефакты |
|---|---|
| M10 | 40 вопросов, 25 development и 15 holdout. Группы переформулировок закреплены за одним разделом. Эксперименты с retrieval описаны в [отчёте](EVALUATION_REPORT.md). Результаты сохранены в [metrics.json](../evaluation/metrics.json). |
| M12 | 17 новых контрольных сценариев и отдельная серия для известных ошибок M10. [Протокол и результаты](HACKATHON_COMPLIANCE_REAUDIT.md) · [Набор](../evaluation/m12_control.json) · [Метрики](../evaluation/m12_metrics.json) |
| Evidence-First | Три целевые регрессии для кода `2e96d56`. Они проверяют конкретные исправления, общая точность финальной версии требует отдельной контрольной оценки. [Результаты](EVIDENCE_FIRST_REGRESSION.md) |

Сценарии запуска и пересчёта находятся в [evaluation/](../evaluation/). Сырые ответы и журналы хранятся локально. Для новой оценки фиксируйте состав корпуса, модели, параметры поиска и выборку до прогона. Отдельно показывайте числители, знаменатели и технические ошибки. Формулы показателей описаны в [отчёте M10](EVALUATION_REPORT.md#формулы). Числовые цели из [спецификации](SPECIFICATION.md#nfr) относятся к внутренним ориентирам.
