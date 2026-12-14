import type { ChatRequest, ChatResponse, Document, DocumentList, Error as ErrorBody, Health, SearchRequest, SearchResponse, Upload } from "../types/api";

export const API_ROOT = "/api/v1";
const statusMessages: Record<number, string> = {
  401: "Для доступа введите действующий операторский токен.",
  403: "Сервер отклонил операцию.",
  404: "Документ не найден.",
  409: "Документ уже загружен или его состояние изменилось.",
  413: "Файл превышает допустимый размер.",
  415: "Поддерживаются PDF, TXT, Markdown (.md) и HTML.",
  422: "Проверьте поля запроса.",
  429: "Слишком много запросов. Попробуйте позже.",
  500: "Внутренняя ошибка сервера.",
  502: "Сервис не смог проверить ответ Gemini.",
  503: "Сервис временно недоступен.",
  504: "Сервис не дождался ответа Gemini.",
};
const codeMessages: Record<string, string> = {
  duplicate_document: "Этот файл уже загружен. Найдите его в списке документов.",
  source_not_approved: "Файл не допущен к обработке по реестру корпуса.",
  source_metadata_mismatch: "Метаданные файла не совпадают с утверждённой записью в реестре.",
  processing_not_authorized: "Подтвердите допустимость обработки и показа выдержек.",
  source_reference_required: "Укажите официальный URL или разрешите выдачу оригинала, если это предусмотрено реестром.",
  file_format_mismatch: "Содержимое файла не соответствует заявленному формату.",
  gemini_not_configured: "Backend не настроен для обращения к Gemini.",
  ingestion_queue_unavailable: "Очередь обработки недоступна. Попробуйте позже.",
};

export class ApiError extends Error {
  constructor(readonly status: number, readonly retryable: boolean, readonly requestId?: string, message?: string) {
    super(message ?? statusMessages[status] ?? "Не удалось выполнить запрос.");
  }
}

type RequestOptions = RequestInit & { token?: string; allowDegradedHealth?: boolean };
async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { token, allowDegradedHealth, ...init } = options;
  const headers = new Headers(init.headers);
  if (token) {
    try {
      headers.set("X-Operator-Token", token);
    } catch {
      throw new ApiError(401, false);
    }
  }
  let response: Response;
  try {
    response = await fetch(API_ROOT + path, { ...init, headers, cache: "no-store", redirect: "error" });
  } catch (error) {
    if (init.signal?.aborted) throw error;
    throw new ApiError(0, true, undefined, "Нет соединения с API. Проверьте подключение и повторите запрос.");
  }
  if (response.status === 204) return undefined as T;
  const body = await response.json().catch(() => null);
  if (response.ok && body !== null) return body as T;
  if (allowDegradedHealth && response.status === 503 && body?.status === "degraded") return body as T;
  const error = body as Partial<ErrorBody> | null;
  throw new ApiError(response.status, error?.retryable === true || (!error && response.status >= 500),
    error?.request_id, error?.code ? codeMessages[error.code] : undefined);
}

const documentPath = (id: string) => "/documents/" + encodeURIComponent(id);
export const api = {
  health: (signal: AbortSignal) => request<Health>("/health", { signal, allowDegradedHealth: true }),
  chat: (body: ChatRequest, signal: AbortSignal, token?: string) => request<ChatResponse>("/chat", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal, token,
  }),
  search: (body: SearchRequest, token: string, signal: AbortSignal) => request<SearchResponse>("/search", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal, token,
  }),
  documents: (token: string, signal: AbortSignal) => request<DocumentList>("/documents", { token, signal }),
  document: (id: string, token: string, signal: AbortSignal) => request<Document>(documentPath(id), { token, signal }),
  upload: (input: Upload, token: string, signal: AbortSignal) => {
    const body = new FormData();
    for (const [field, value] of Object.entries(input)) {
      if (value !== undefined) body.set(field, value instanceof File ? value : String(value));
    }
    return request<Document>("/documents", { method: "POST", token, signal, body });
  },
  deleteDocument: (id: string, token: string, signal: AbortSignal) =>
    request<void>(documentPath(id), { method: "DELETE", token, signal }),
};
