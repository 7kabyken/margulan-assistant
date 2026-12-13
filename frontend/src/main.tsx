import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { getHealth } from "./services/api";
import type { Health } from "./types/api";
import "./style.css";

function App() {
  const [health, setHealth] = useState<Health>();
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    getHealth(controller.signal).then(setHealth).catch(() => {
      if (!controller.signal.aborted) setFailed(true);
    });
    return () => controller.abort();
  }, [attempt]);

  function refresh() {
    setHealth(undefined);
    setFailed(false);
    setAttempt((previous) => previous + 1);
  }

  return (
    <main>
      <header>
        <h1>Margulan Assistant</h1>
        <p>Неофициальный проект для хакатона</p>
      </header>
      <section aria-labelledby="health-heading">
        <h2 id="health-heading">Состояние сервиса</h2>
        <div role="status">
          {health ? (
            <>
              <p className={health.status === "ok" ? "success" : "error"}>
                {health.status === "ok" ? "API доступен" : "Сбой локальных компонентов"}
              </p>
              <dl>
                <div><dt>SQLite</dt><dd>{health.sqlite === "ok" ? "Работает" : "Ошибка"}</dd></div>
                <div><dt>Qdrant Local</dt><dd>{health.qdrant === "ok" ? "Работает" : "Ошибка"}</dd></div>
                <div><dt>Ключ Gemini</dt><dd>{health.gemini_configured ? "Задан" : "Отсутствует"}</dd></div>
                <div><dt>Готовые документы</dt><dd>{health.sqlite === "ok" ? health.ready_documents : "Недоступно"}</dd></div>
              </dl>
            </>
          ) : (
            <p className={failed ? "error" : undefined}>
              {failed ? "Не удалось проверить состояние API." : "Проверяем соединение…"}
            </p>
          )}
        </div>
        <button type="button" onClick={refresh} disabled={!health && !failed}>Проверить снова</button>
      </section>
    </main>
  );
}

createRoot(document.getElementById("root")!).render(<App />);
