import { ApiError } from "../api/client";

export function ErrorNotice({ error, retry }: { error: unknown; retry?: () => void }) {
  const apiError = error instanceof ApiError ? error : null;
  return <div className="notice error" role="alert">
    <p>{apiError?.message ?? "Не удалось выполнить запрос."}</p>
    {apiError?.requestId && <small>Код запроса {apiError.requestId}</small>}
    {retry && apiError?.retryable && <button type="button" onClick={retry}>Повторить</button>}
  </div>;
}
