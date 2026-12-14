import { useEffect, useRef, useState } from "react";
import { ApiError, api } from "../../shared/api/client";
import type { Candidate, DebugTrace, RetrievalTrace, SearchResponse } from "../../shared/types/api";
import { ErrorNotice } from "../../shared/ui/ErrorNotice";

const reasons: Record<Candidate["reason"], string> = {
  selected: "В контексте", below_threshold: "Ниже порога", duplicate: "Дубликат",
  context_limit: "Лимит фрагментов", budget_limit: "Лимит объёма",
};
const analyses = {
  sufficient: "Контекста достаточно", partial: "Достаточно для части запроса",
  insufficient: "Контекста недостаточно", needs_clarification: "Требуется уточнение",
  conflicting: "Источники расходятся",
};
const stages: Record<string, string> = {
  active_snapshot: "Снимок корпуса", query_preparation: "Подготовка запроса", query_rewrite: "Уточнение запроса",
  embedding: "Эмбеддинги", retrieval: "Поиск", revision_recheck: "Проверка ревизий",
  interpretation: "Интерпретация", citation_validation: "Проверка цитат", generation: "Генерация",
  semantic_validation: "Смысловая проверка", response_assembly: "Сборка ответа", total: "Всего",
};
const format = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 4 });

function Timings({ data }: { data: Record<string, number> }) {
  return <details className="fragment">
    <summary>Время обработки</summary>
    <dl className="metadata">{Object.entries(data).map(([stage, ms]) => <div key={stage}>
      <dt>{stages[stage] ?? stage}</dt><dd>{format.format(ms)} мс</dd>
    </div>)}</dl>
  </details>;
}

function Retrieval({ trace }: { trace: RetrievalTrace }) {
  const selected = new Map(trace.selected_context.map(source => [source.chunk_id, source]));
  return <div className="inspector-retrieval">
    <dl className="metadata">
      <dt>Поисковый запрос</dt><dd>{trace.search_query}</dd>
      <dt>Top-k кандидатов</dt><dd>{trace.candidate_top_k}</dd>
      <dt>Top-k контекста</dt><dd>{trace.context_top_k}</dd>
      <dt>Порог cosine</dt><dd>{format.format(trace.threshold)}</dd>
    </dl>
    <p className="small muted">Cosine similarity · шкала от −1 до 1</p>
    {trace.candidates.length === 0 ? <p>Кандидатов нет.</p> : <ol className="inspector-candidates">
      {[...trace.candidates].sort((a, b) => a.rank - b.rank).map(candidate => {
        const source = selected.get(candidate.chunk_id);
        return <li key={candidate.chunk_id} value={candidate.rank}>
          <div className="candidate-heading">
            <span>{source?.title ?? candidate.chunk_id}</span>
            <span className={"badge " + (candidate.selected ? "ready" : "")}>{reasons[candidate.reason]}</span>
          </div>
          <div className="candidate-score">
            <meter min={-1} max={1} value={candidate.score} aria-label="Cosine similarity" />
            <span>{format.format(candidate.score)}</span>
          </div>
          {source && <details className="fragment">
            <summary>Текст в контексте</summary>
            <p>{source.text}</p>
          </details>}
        </li>;
      })}
    </ol>}
  </div>;
}

export function InspectorTrace({ debug, requestId }: { debug: DebugTrace; requestId: string }) {
  return <details className="answer-divider inspector">
    <summary>Диагностика ответа</summary>
    <dl className="metadata">
      <dt>ID запроса</dt><dd>{requestId}</dd>
      <dt>Исходный вопрос</dt><dd>{debug.original_question ?? "Нет данных"}</dd>
      <dt>Интерпретация</dt><dd>{debug.analysis_status ? analyses[debug.analysis_status] : "Не запускалась"}</dd>
      <dt>Проверка цитат</dt><dd>{debug.citation_checks_passed == null ? "Нет результата"
        : debug.citation_checks_passed ? "Пройдена" : "Не пройдена"}</dd>
      <dt>Смысловая проверка</dt><dd>{{
        not_run: "Нет результата", passed: "Пройдена", failed: "Не пройдена",
      }[debug.semantic_check]}</dd>
      <dt>HTTP-попытки Gemini</dt><dd>{debug.gemini_http_attempts ?? "Нет данных"}</dd>
    </dl>
    <Timings data={debug.timings_ms} />
    {debug.retrieval ? <Retrieval trace={debug.retrieval} /> : <p className="muted">Поиск не запускался.</p>}
    {debug.supplemental_retrieval && <details className="fragment" open>
      <summary>Поиск по второй части вопроса</summary>
      <Retrieval trace={debug.supplemental_retrieval} />
    </details>}
  </details>;
}

function SearchExperiment({ token, onDenied }: { token: string; onDenied: () => void }) {
  const active = useRef<AbortController | null>(null);
  const [result, setResult] = useState<SearchResponse | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [waiting, setWaiting] = useState(false);
  useEffect(() => () => active.current?.abort(), []);

  async function run(fields: FormData) {
    const query = String(fields.get("query") ?? "").trim();
    if (!query || active.current) return;
    const controller = new AbortController();
    active.current = controller;
    setWaiting(true);
    setError(null);
    setResult(null);
    try {
      const response = await api.search({
        query, candidate_top_k: Number(fields.get("candidates")),
        context_top_k: Number(fields.get("context")), threshold: Number(fields.get("threshold")),
      }, token, controller.signal);
      if (!controller.signal.aborted) setResult(response);
    } catch (failure) {
      if (!controller.signal.aborted) {
        if (failure instanceof ApiError && failure.status === 401) onDenied();
        else setError(failure);
      }
    } finally {
      active.current = null;
      if (!controller.signal.aborted) setWaiting(false);
    }
  }

  return <details className="fragment">
    <summary>Проверить поиск отдельно</summary>
    <form className="inspector-form" onSubmit={event => {
      event.preventDefault();
      void run(new FormData(event.currentTarget));
    }}>
      <label className="field">Поисковый запрос<input name="query" required maxLength={2000} /></label>
      <div className="inspector-options">
        <label className="field">Кандидаты<input name="candidates" type="number" min={1} max={50} defaultValue={10} required /></label>
        <label className="field">Контекст<input name="context" type="number" min={1} max={20} defaultValue={5} required /></label>
        <label className="field">Порог cosine<input name="threshold" type="number" min={-1} max={1} step="any" defaultValue={0.65} required /></label>
      </div>
      <button type="submit" disabled={waiting}>{waiting ? "Ищем…" : "Запустить поиск"}</button>
    </form>
    {error != null && <ErrorNotice error={error} />}
    {result && <>
      <p className="small muted">ID поиска · {result.request_id}</p>
      <Retrieval trace={result.retrieval} /><Timings data={result.timings_ms} />
    </>}
  </details>;
}

export function InspectorControls({ token, setToken, enabled, setEnabled }: {
  token: string; setToken: (value: string) => void; enabled: boolean; setEnabled: (value: boolean) => void;
}) {
  const [draft, setDraft] = useState("");
  const [denied, setDenied] = useState(false);
  function close(unauthorized: boolean) {
    setDenied(unauthorized);
    setEnabled(false);
    setToken("");
  }
  return <details className="panel inspector inspector-controls">
    <summary>RAG Inspector</summary>
    {token ? <>
      <div className="inspector-actions">
        <label className="check"><input type="checkbox" checked={enabled}
          onChange={event => setEnabled(event.target.checked)} />Диагностика следующих ответов</label>
        <button type="button" onClick={() => close(false)}>Закрыть доступ</button>
      </div>
      <SearchExperiment token={token} onDenied={() => close(true)} />
    </> : <form className="inspector-form" onSubmit={event => {
      event.preventDefault();
      if (!draft.trim()) return;
      setDenied(false);
      setToken(draft.trim());
      setDraft("");
      setEnabled(true);
    }}>
      {denied && <p role="alert" className="notice error">Токен отклонён. Введите действующий операторский токен.</p>}
      <label className="field">Операторский токен<input type="password" autoComplete="off" spellCheck={false}
        value={draft} onChange={event => setDraft(event.target.value)} required /></label>
      <button type="submit" disabled={!draft.trim()}>Включить диагностику</button>
    </form>}
  </details>;
}
