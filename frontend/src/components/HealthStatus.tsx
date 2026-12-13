import { useEffect, useState } from "react";
import { api } from "../shared/api/client";
import type { Health } from "../shared/types/api";

export function HealthStatus({ revision }: { revision: number }) {
  const [health, setHealth] = useState<Health | "offline" | null>(null);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    api.health(controller.signal).then(result => {
      if (!controller.signal.aborted) setHealth(result);
    }).catch(() => {
      if (!controller.signal.aborted) setHealth("offline");
    });
    return () => controller.abort();
  }, [revision, attempt]);

  const label = health === "offline" ? "API недоступен" : !health ? "Проверяем API…"
    : health.status === "ok" ? "API доступен" : "Сбой локальных компонентов";
  return <details className="health">
    <summary className="health-pill"><span className={"dot " + (health && health !== "offline" ? health.status : "")} />
      <span role="status">{label}{health && health !== "offline" && health.sqlite === "ok" && <> · В базе: {health.ready_documents}</>}</span>
    </summary>
    <div className="health-details panel">
      {health && health !== "offline" && <dl className="metadata">
        <dt>SQLite</dt><dd>{health.sqlite === "ok" ? "В норме" : "Сбой"}</dd>
        <dt>Qdrant Local</dt><dd>{health.qdrant === "ok" ? "В норме" : "Сбой"}</dd>
        <dt>Ключ Gemini</dt><dd>{health.gemini_configured ? "Настроен" : "Отсутствует"}</dd>
        <dt>Готовые документы</dt><dd>{health.sqlite === "ok" ? health.ready_documents : "Недоступно"}</dd>
      </dl>}
      <button type="button" onClick={() => { setHealth(null); setAttempt(attempt + 1); }}>Проверить снова</button>
    </div>
  </details>;
}
