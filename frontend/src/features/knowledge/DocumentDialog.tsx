import { useEffect, useRef, useState } from "react";
import { ApiError, api } from "../../shared/api/client";
import type { Document, DocumentStatus } from "../../shared/types/api";
import { Dialog } from "../../shared/ui/Dialog";
import { ErrorNotice } from "../../shared/ui/ErrorNotice";
import { SourceLink } from "../../shared/ui/Link";
import { categoryLabels, documentLabels, temporalLabels } from "../../shared/ui/labels";

const pending: DocumentStatus[] = ["uploaded", "processing", "embedding", "indexing"];

export function DocumentDialog({ initial, accepted, token, onClose, onUpdate, onDeleted, onUnauthorized, refreshHealth }: {
  initial: Document; accepted: boolean; token: string; onClose: () => void;
  onUpdate: (document: Document) => void; onDeleted: (id: string) => void; onUnauthorized: () => void;
  refreshHealth: () => void;
}) {
  const [document, setDocument] = useState(initial);
  const [error, setError] = useState<unknown>(null);
  const [deleteError, setDeleteError] = useState<unknown>(null);
  const [confirming, setConfirming] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const deleteRequest = useRef<AbortController | null>(null);
  const id = initial.id;

  useEffect(() => {
    if (confirming) return;
    const controller = new AbortController();
    let processing = pending.includes(initial.status);
    let timer: ReturnType<typeof setTimeout>;
    async function refresh() {
      try {
        const result = await api.document(id, token, controller.signal);
        if (controller.signal.aborted) return;
        setDocument(result);
        setError(null);
        onUpdate(result);
        if (processing && result.status === "ready") refreshHealth();
        processing = pending.includes(result.status);
        if (processing) timer = setTimeout(refresh, 1500);
      } catch (error) {
        if (controller.signal.aborted) return;
        if (error instanceof ApiError && error.status === 401) onUnauthorized();
        else {
          setError(error);
          if (processing && error instanceof ApiError && error.retryable) timer = setTimeout(refresh, 1500);
        }
      }
    }
    if (accepted && attempt === 0) timer = setTimeout(refresh, 1500);
    else void refresh();
    return () => { clearTimeout(timer); controller.abort(); };
  }, [accepted, attempt, confirming, id, initial.status, onUnauthorized, onUpdate, refreshHealth, token]);

  useEffect(() => () => deleteRequest.current?.abort(), []);
  async function remove() {
    if (deleteRequest.current) return;
    const controller = new AbortController();
    deleteRequest.current = controller;
    setDeleting(true);
    setDeleteError(null);
    try {
      await api.deleteDocument(id, token, controller.signal);
      if (!controller.signal.aborted) onDeleted(id);
    } catch (error) {
      if (controller.signal.aborted) return;
      if (error instanceof ApiError && error.status === 401) onUnauthorized();
      else setDeleteError(error);
    } finally {
      if (!controller.signal.aborted) setDeleting(false);
      deleteRequest.current = null;
    }
  }

  const file = document.share_original && document.status === "ready" ? "/api/v1/documents/" + id + "/file" : null;
  return <Dialog title={confirming ? "Удалить документ?" : "Документ"} onClose={onClose}>
    <h3>{document.title}</h3>
    {confirming ? <>
      <p>Документ и его фрагменты будут удалены из базы знаний.</p>
      {deleteError != null && <ErrorNotice error={deleteError} />}
      <div className="actions">
        <button type="button" disabled={deleting} onClick={() => setConfirming(false)}>Вернуться</button>
        <button type="button" className="danger" disabled={deleting} onClick={remove}>Подтвердить удаление</button>
      </div>
      {deleting && <p role="status">Удаляем документ…</p>}
    </> : <>
      <p className="document-state" role="status">
        {accepted && pending.includes(document.status) && "Файл принят · "}{documentLabels[document.status]}
      </p>
      {error != null && <><ErrorNotice error={error} />
        <button type="button" onClick={() => { setError(null); setAttempt(value => value + 1); }}>Обновить статус</button></>}
      <dl className="metadata">
        <dt>Формат</dt><dd>{document.format.toUpperCase()}</dd>
        <dt>Категория</dt><dd>{categoryLabels[document.category]}</dd>
        <dt>Версия</dt><dd>{document.version ?? "Не указана"}</dd>
        <dt>Актуальность</dt><dd>{temporalLabels[document.temporal_status]}</dd>
        {document.temporal_checked_at && <><dt>Дата сверки</dt><dd>{new Date(document.temporal_checked_at).toLocaleDateString("ru")}</dd></>}
        {document.valid_from && <><dt>Действует с</dt><dd>{document.valid_from}</dd></>}
        {document.valid_until && <><dt>Действует до</dt><dd>{document.valid_until}</dd></>}
        {document.page_count !== null && <><dt>Страниц</dt><dd>{document.page_count}</dd></>}
        <dt>Фрагментов</dt><dd>{document.chunk_count}</dd>
        {document.error_code && <><dt>Код ошибки</dt><dd>{document.error_code}</dd></>}
      </dl>
      {document.summary && <p>{document.summary}</p>}
      <div className="document-links">
        <SourceLink url={document.source_url}>Первоисточник</SourceLink>
        <SourceLink url={file} documentId={id}>Скачать доступный оригинал</SourceLink>
      </div>
      {!pending.includes(document.status) && document.status !== "deleting" &&
        <div className="actions"><button className="danger" type="button" onClick={() => setConfirming(true)}>Удалить документ</button></div>}
    </>}
  </Dialog>;
}
