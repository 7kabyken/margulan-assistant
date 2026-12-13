import { expect, type Page, type Route } from "@playwright/test";
import type { ChatResponse, Document, Error as ErrorBody, Health } from "../src/shared/types/api";

export const token = "playwright-only-operator";
export const health: Health = {
  status: "ok", sqlite: "ok", qdrant: "ok", gemini_configured: true, ready_documents: 1,
};
export const document: Document = {
  id: "00000000-0000-0000-0000-000000000001",
  title: "Тестовый академический документ", format: "md", category: "academic", language: "ru",
  source_url: "https://example.org/primary", share_original: false, version: "Редакция для тестов",
  valid_from: null, valid_until: null, temporal_status: "verified_current", temporal_checked_at: null,
  status: "ready", size_bytes: 150, page_count: null, chunk_count: 4, summary: null, error_code: null,
  created_at: "2026-12-01T00:00:00Z", updated_at: "2026-12-01T00:00:00Z",
};
const quote = "Цитата из тестового документа.";
export const response: ChatResponse = {
  request_id: "chat-test-id", status: "answered", answer: "По документам корпуса.\nФраза из тестового ответа.",
  claims: [{ id: "claim-id", text: "Фраза из тестового ответа.", evidence_ids: ["ref-id"] }],
  evidence: [{ id: "ref-id", chunk_id: "chunk-id", quote, char_start: 2, char_end: 2 + Array.from(quote).length }],
  sources: [{
    chunk_id: "chunk-id", document_id: document.id, title: document.title, url: document.source_url!,
    page_start: 3, page_end: 4, clause: "2.1", temporal_status: "verified_current",
    version: document.version, score: 0.85, text: "🧪 Цитата из тестового документа. Следующее предложение.",
  }],
  action_plan: [], missing_information: [], clarification_question: null, debug: null,
};

export const refusal: ChatResponse = {
  ...response, status: "insufficient_context", answer: "В доступных документах ответа нет.",
  claims: [], evidence: [], sources: [], missing_information: ["Срок подачи"],
};

export function error(code: string, retryable = false): ErrorBody {
  return { request_id: "test-error-id", code, message: "Test API error", retryable };
}

export async function useFixtures(page: Page) {
  await page.route("**/api/v1/**", route => route.fulfill({ status: 500, json: error("unexpected_test_request") }));
  await page.route("**/api/v1/health", route => route.fulfill({ json: health }));
}

export async function login(page: Page, value = token) {
  await page.getByLabel("Операторский токен").fill(value);
  await page.getByRole("button", { name: "Открыть базу" }).click();
}

export async function question(page: Page, value: string) {
  const input = page.getByLabel("Вопрос", { exact: true });
  await input.fill(value);
  await input.press("Enter");
}

export function assertOperator(route: Route) {
  expect(route.request().headers()["x-operator-token"]).toBe(token);
}
