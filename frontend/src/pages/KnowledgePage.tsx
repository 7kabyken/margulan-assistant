import { useCallback, useEffect, useRef, useState } from "react";
import { Icon } from "../components/Icons";
import { DocumentDialog } from "../features/knowledge/DocumentDialog";
import { UploadDialog } from "../features/knowledge/UploadDialog";
import { ApiError, api } from "../shared/api/client";
import type { Document, DocumentList } from "../shared/types/api";
import { ErrorNotice } from "../shared/ui/ErrorNotice";
import { SourceLink } from "../shared/ui/Link";
import { categoryLabels, documentLabels } from "../shared/ui/labels";

type Panel = "upload" | { document: Document; accepted: boolean } | null;

export function KnowledgePage({ token, setToken, refreshHealth }: {
  token: string; setToken: (token: string) => void; refreshHealth: () => void;
}) {
  const [draft, setDraft] = useState("");
  const [list, setList] = useState<DocumentList | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [denied, setDenied] = useState(false);
  const [loading, setLoading] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("");
  const [status, setStatus] = useState("");
  const [panel, setPanel] = useState<Panel>(null);
  const [notice, setNotice] = useState("");
  const tokenInput = useRef<HTMLInputElement>(null);

  const clearAccess = useCallback(() => {
    setList(null);
    setLoading(false);
    setError(null);
    setPanel(null);
    setDraft("");
    setNotice("");
    setToken("");
  }, [setToken]);

  const unauthorized = useCallback(() => {
    clearAccess();
    setDenied(true);
  }, [clearAccess]);

  useEffect(() => {
    if (denied && !token) tokenInput.current?.focus();
  }, [denied, token]);

  useEffect(() => {
    if (!token) return;
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    api.documents(token, controller.signal).then(result => {
      if (!controller.signal.aborted) setList(result);
    }).catch(error => {
      if (controller.signal.aborted) return;
      if (error instanceof ApiError && error.status === 401) unauthorized();
      else setError(error);
    }).finally(() => {
      if (!controller.signal.aborted) setLoading(false);
    });
    return () => controller.abort();
  }, [attempt, token, unauthorized]);

  const update = useCallback((document: Document) => {
    setList(previous => {
      if (!previous) return previous;
      const exists = previous.items.some(item => item.id === document.id);
      const items = exists ? previous.items.map(item => item.id === document.id ? document : item) : [document, ...previous.items];
      return { items, total: previous.total + (exists ? 0 : 1) };
    });
  }, []);

  const refresh = () => setAttempt(value => value + 1);

  const ready = list?.items.filter(item => item.status === "ready") ?? [];
  const normalized = query.trim().toLocaleLowerCase("ru");
  const items = list?.items.filter(item => item.title.toLocaleLowerCase("ru").includes(normalized)
    && (!category || item.category === category) && (!status || item.status === status));

  return <div className="wrap knowledge">
    <div className="page-heading">
      <div><h1>База знаний</h1><p className="muted">Документы и состояние индексации</p></div>
      {token && list && <button type="button" className="primary with-icon" onClick={() => setPanel("upload")}>
        <Icon name="plus" />Добавить документ
      </button>}
    </div>
    {!token ? <section className="panel access-card" aria-labelledby="access-heading">
      <span className="tile-icon"><Icon name="books" /></span>
      <h2 id="access-heading">Доступ оператора</h2>
      <p className="muted">Введите токен, чтобы просматривать документы и управлять корпусом.</p>
      {denied && <p className="notice error" role="alert">Токен отклонён. Введите действующий операторский токен.</p>}
      <form onSubmit={event => {
        event.preventDefault();
        if (draft.trim()) { setDenied(false); setToken(draft.trim()); setDraft(""); }
      }}>
        <label htmlFor="or-token">Операторский токен</label>
        <input id="or-token" ref={tokenInput} type="password" required value={draft} autoComplete="off" spellCheck={false}
          onChange={event => setDraft(event.target.value)} />
        <button className="primary" type="submit" disabled={!draft.trim()}>Открыть базу</button>
      </form>
    </section> : <>
      <div className="operator-bar">
        <span role="status">{loading ? "Получаем документы…" : notice || (list ? "Доступ оператора открыт" : "")}</span>
        <div><button type="button" onClick={() => { refresh(); refreshHealth(); }} disabled={loading || !!panel}>Обновить</button>
          <button type="button" onClick={clearAccess}>Закрыть доступ</button></div>
      </div>
      {error != null && <ErrorNotice error={error} retry={refresh} />}
      {list && <><div className="kpis">
        <div className="panel"><span>Всего документов</span><strong>{list.total}</strong></div>
        <div className="panel"><span>Готовы к поиску</span><strong>{ready.length}</strong></div>
        <div className="panel"><span>Фрагменты готовых</span><strong>{ready.reduce((total, item) => total + item.chunk_count, 0)}</strong></div>
      </div>
      <section className="panel document-list" aria-label="Документы">
        <div className="filters">
          <label>Поиск<input type="search" value={query} placeholder="По названию" onChange={event => setQuery(event.target.value)} /></label>
          <div className="field"><label htmlFor="category-filter">Категория</label>
            <select id="category-filter" value={category} onChange={event => setCategory(event.target.value)}>
            <option value="">Все категории</option>{Object.entries(categoryLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select></div>
          <div className="field"><label htmlFor="status-filter">Статус</label>
            <select id="status-filter" value={status} onChange={event => setStatus(event.target.value)}>
            <option value="">Все статусы</option>{Object.entries(documentLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select></div>
        </div>
        {items?.length ? <table aria-label="Документы базы знаний">
          <thead><tr><th scope="col">Документ</th><th scope="col">Формат</th><th scope="col">Фрагменты</th><th scope="col">Статус</th><th scope="col">Источник</th></tr></thead>
          <tbody>{items.map(item => <tr key={item.id}>
            <td><button className="document-title" type="button" onClick={() => setPanel({ document: item, accepted: false })}>{item.title}</button>
              <p className="small muted">{categoryLabels[item.category]}{item.version && " · " + item.version}</p>
            </td>
            <td><span className="mobile-label">Формат </span>{item.format.toUpperCase()}</td>
            <td><span className="mobile-label">Фрагментов </span>{item.chunk_count}</td>
            <td><span className={"badge " + item.status}>{documentLabels[item.status]}</span></td>
            <td><SourceLink url={item.source_url}>Первоисточник</SourceLink>
              {!item.source_url && <span className="muted">В деталях</span>}</td>
          </tr>)}</tbody>
        </table> : <p className="muted">{list.total ? "Подходящих документов нет." : "Документов пока нет."}</p>}
      </section></>}
      {panel === "upload" && <UploadDialog token={token} onUnauthorized={unauthorized}
        onClose={() => { setPanel(null); refresh(); }} onUploaded={document => {
          update(document);
          setNotice("");
          setPanel({ document, accepted: true });
        }} />}
      {panel && panel !== "upload" && <DocumentDialog key={panel.document.id} initial={panel.document}
        accepted={panel.accepted} token={token} onUpdate={update} onUnauthorized={unauthorized} refreshHealth={refreshHealth}
        onClose={() => { setPanel(null); refresh(); refreshHealth(); }}
        onDeleted={() => {
          setPanel(null);
          setNotice("Документ удалён.");
          refresh();
          refreshHealth();
        }} />}
    </>}
  </div>;
}
