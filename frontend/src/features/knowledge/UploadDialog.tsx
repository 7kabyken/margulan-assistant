import { useEffect, useRef, useState, type FormEvent } from "react";
import { ApiError, api } from "../../shared/api/client";
import type { Document, Upload } from "../../shared/types/api";
import { Dialog } from "../../shared/ui/Dialog";
import { ErrorNotice } from "../../shared/ui/ErrorNotice";
import { categoryLabels, temporalLabels } from "../../shared/ui/labels";
import { httpUrl } from "../../shared/ui/Link";

const FILE_LIMIT = 20 * 1024 * 1024;

export function UploadDialog({ token, onClose, onUploaded, onUnauthorized }: {
  token: string; onClose: () => void; onUploaded: (document: Document) => void; onUnauthorized: () => void;
}) {
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const active = useRef<AbortController | null>(null);
  useEffect(() => () => active.current?.abort(), []);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (active.current) return;
    const form = new FormData(event.currentTarget);
    const read = (field: string) => String(form.get(field) ?? "").trim() || undefined;
    const file = form.get("file");
    const title = read("title");
    const source_url = read("source_url");
    const share = form.has("share_original");
    const timestamp = read("temporal_checked_at");
    const checkedAt = timestamp === undefined ? undefined : new Date(timestamp);
    const validation = !(file instanceof File) || !file.size ? "Выберите непустой файл."
      : file.size > FILE_LIMIT ? "Максимальный размер файла — 20 МиБ."
      : !/\.(pdf|txt|md|html)$/i.test(file.name) ? "Поддерживаются PDF, TXT, Markdown (.md) и HTML."
      : !title ? "Укажите название документа."
      : source_url && !httpUrl(source_url) ? "Укажите корректный URL с HTTP или HTTPS."
      : !source_url && !share ? "Укажите официальный URL или разрешите выдачу оригинала согласно реестру."
      : !form.has("processing_authorized") ? "Подтвердите допустимость обработки и показа выдержек."
      : checkedAt && !Number.isFinite(checkedAt.getTime()) ? "Проверьте дату сверки актуальности." : null;
    if (validation || !(file instanceof File) || !title) {
      setError(new ApiError(422, false, undefined, validation ?? undefined));
      return;
    }

    const input: Upload = {
      file, title, source_url, category: form.get("category") as Upload["category"], processing_authorized: true,
      share_original: share, version: read("version"), language: read("language") as Upload["language"],
      valid_from: read("valid_from"), valid_until: read("valid_until"),
      temporal_status: read("temporal_status") as Upload["temporal_status"],
      temporal_checked_at: checkedAt?.toISOString(),
    };
    const controller = new AbortController();
    active.current = controller;
    setBusy(true);
    setError(null);
    try {
      const document = await api.upload(input, token, controller.signal);
      if (!controller.signal.aborted) onUploaded(document);
    } catch (error) {
      if (controller.signal.aborted) return;
      if (error instanceof ApiError && error.status === 401) onUnauthorized();
      else setError(error);
    } finally {
      if (!controller.signal.aborted) setBusy(false);
      active.current = null;
    }
  }

  return <Dialog title="Добавить документ" onClose={onClose}>
    <p className="notice warning">Загрузка доступна для допущенных источников. Сервер сверяет файл и метаданные с реестром корпуса.</p>
    <form className="upload-form" onSubmit={submit}>
      <fieldset disabled={busy}>
        <label>Файл · PDF, TXT, MD или HTML до 20 МиБ<input type="file" name="file" accept=".pdf,.txt,.md,.html" required /></label>
        <label>Название<input name="title" required maxLength={250} /></label>
        <div className="fields">
          <div className="field"><label htmlFor="upload-category">Категория</label>
            <select id="upload-category" name="category">{Object.entries(categoryLabels).map(([value, label]) =>
              <option key={value} value={value}>{label}</option>)}</select></div>
          <label>Версия<input name="version" /></label>
        </div>
        <label>Официальный URL<input type="url" name="source_url" placeholder="https://…" /></label>
        <details>
          <summary>Дополнительные метаданные</summary>
          <div className="fields">
            <div className="field"><label htmlFor="upload-language">Язык</label>
              <select id="upload-language" name="language">
                <option value="">По реестру</option><option value="ru">Русский</option><option value="kk">Казахский</option>
                <option value="en">Английский</option><option value="mixed">Несколько языков</option><option value="unknown">Неизвестен</option>
              </select></div>
            <div className="field"><label htmlFor="upload-freshness">Актуальность</label>
              <select id="upload-freshness" name="temporal_status"><option value="">По реестру</option>
                {Object.entries(temporalLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></div>
            <label>Действует с<input type="date" name="valid_from" /></label>
            <label>Действует до<input type="date" name="valid_until" /></label>
          </div>
          <label>Дата сверки (местное время)<input type="datetime-local" name="temporal_checked_at" step="1" /></label>
        </details>
        <label className="check"><input type="checkbox" name="share_original" /> Выдача оригинала разрешена реестром корпуса</label>
        <label className="check"><input type="checkbox" name="processing_authorized" required />
          Подтверждаю допустимость обработки через Gemini и показа выдержек пользователям.</label>
        {error != null && <ErrorNotice error={error} />}
        {busy && <p role="status">Отправляем документ…</p>}
        <div className="actions"><button type="submit" className="primary">Загрузить</button></div>
      </fieldset>
    </form>
  </Dialog>;
}
