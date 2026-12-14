import { expect, test } from "@playwright/test";
import type { ChatResponse, RetrievalTrace } from "../src/shared/types/api";
import { assertOperator, error, question, response, token, useFixtures } from "./fixtures";

const retrieval: RetrievalTrace = {
  search_query: "восстановленный запрос", candidate_top_k: 10, context_top_k: 5, threshold: 0.65,
  selected_chunk_ids: ["chunk-id"], selected_context: response.sources,
  candidates: [
    { rank: 2, chunk_id: "excluded-id", document_id: response.sources[0].document_id,
      score: -0.13, selected: false, reason: "below_threshold" },
    { rank: 1, chunk_id: "chunk-id", document_id: response.sources[0].document_id,
      score: 0.85, selected: true, reason: "selected" },
  ],
};
const debug: NonNullable<ChatResponse["debug"]> = {
  original_question: "Уточнение", retrieval, analysis_status: "partial", citation_checks_passed: true,
  semantic_check: "passed", gemini_http_attempts: 5, timings_ms: { embedding: 111, total: 781 },
};

test.beforeEach(async ({ page }) => { await useFixtures(page); });

test("inspector presents actual diagnostics and runs an authenticated standalone search", async ({ page }) => {
  await page.route("**/api/v1/chat", async route => {
    assertOperator(route);
    expect(route.request().postDataJSON().include_debug).toBe(true);
    await route.fulfill({ json: { ...response, debug } });
  });
  await page.route("**/api/v1/search", async route => {
    assertOperator(route);
    expect(route.request().postDataJSON()).toMatchObject({
      query: "Отдельный поиск", candidate_top_k: 8, context_top_k: 5, threshold: 0.8,
    });
    await route.fulfill({ json: { request_id: "search-id", retrieval: {
      ...retrieval, search_query: "Отдельный поиск", candidate_top_k: 8, threshold: 0.8,
    }, timings_ms: { total: 520 } } });
  });
  await page.goto("/");
  await page.getByText("RAG Inspector", { exact: true }).click();
  await page.getByLabel("Операторский токен").fill(token);
  await page.getByRole("button", { name: "Включить диагностику" }).click();
  await question(page, "Уточнение");
  await page.getByText("Диагностика ответа").click();
  const inspector = page.locator("article .inspector");
  await expect(inspector).toContainText("восстановленный запрос");
  await expect(inspector).toContainText("Достаточно для части запроса");
  await expect(inspector).toContainText("HTTP-попытки Gemini");
  await expect(inspector.getByText("5", { exact: true })).toHaveCount(2);
  const candidates = inspector.locator(".inspector-candidates > li");
  await expect(candidates.first()).toContainText("В контексте");
  await expect(candidates.last()).toContainText("Ниже порога");
  await expect(candidates.last().locator("meter")).toHaveAttribute("value", "-0.13");
  await inspector.getByText("Текст в контексте").click();
  await expect(inspector.getByText(response.sources[0].text)).toBeVisible();
  await inspector.getByText("Время обработки").click();
  await expect(inspector.getByText("111 мс")).toBeVisible();
  await page.getByText("Проверить поиск отдельно").click();
  await page.getByLabel("Поисковый запрос").fill("Отдельный поиск");
  await page.getByLabel("Кандидаты").fill("8");
  await page.getByLabel("Порог cosine").fill("0.8");
  await page.getByRole("button", { name: "Запустить поиск" }).click();
  await expect(page.getByText("ID поиска · search-id")).toBeVisible();
  await expect(inspector.getByText("chat-test-id")).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  await page.getByRole("button", { name: "Закрыть доступ" }).click();
  await expect(inspector).toHaveCount(0);
  await expect(page.getByText("Ответ по источникам")).toBeVisible();
});

test("invalid credentials leave public chat available", async ({ page }) => {
  await page.route("**/api/v1/chat", async route => {
    const body = route.request().postDataJSON();
    const credential = route.request().headers()["x-operator-token"];
    if (body.include_debug) {
      expect(credential).toBe("invalid");
      await route.fulfill({ status: 401, json: error("operator_unauthorized") });
    } else {
      expect(credential).toBeUndefined();
      await route.fulfill({ json: response });
    }
  });
  await page.goto("/");
  await page.getByText("RAG Inspector", { exact: true }).click();
  await page.getByLabel("Операторский токен").fill("invalid");
  await page.getByRole("button", { name: "Включить диагностику" }).click();
  await question(page, "Проверка отказа");
  await expect(page.getByRole("alert")).toContainText("действующий операторский токен");
  await expect(page.getByText("Диагностика ответа")).toHaveCount(0);
  await page.getByLabel("Диагностика следующих ответов").uncheck();
  await question(page, "Обычный вопрос");
  await expect(page.getByText("Ответ по источникам")).toBeVisible();
});

test("mobile action steps keep progress local and open their evidence", async ({ page }) => {
  const step: ChatResponse["action_plan"][number] = {
    id: "step-id", order: 1, title: "Откройте форму", description: "Выберите форму для своего курса.",
    deadline: null, department: null, required_documents: [], conditions: ["Для первого курса"], evidence_ids: ["ref-id"],
  };
  await page.setViewportSize({ width: 390, height: 840 });
  await page.route("**/api/v1/chat", route => route.fulfill({ json: {
    ...response, status: "partial_answer", missing_information: ["Срок подачи"], action_plan: [step],
  } }));
  await page.goto("/");
  await question(page, "Как подать заявку?");
  const checkbox = page.getByRole("checkbox", { name: step.title });
  await checkbox.check();
  await expect(checkbox).toBeChecked();
  await expect(page.getByText("Условие · Для первого курса")).toBeVisible();
  await expect(page.getByText("Срок подачи")).toBeVisible();
  await expect.poll(() => page.evaluate(() => localStorage.getItem("margulan.journey.chat-test-id")))
    .toBe('["step-id"]');
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  await page.locator(".journey-list").getByRole("button", { name: "Открыть доказательство 1" }).click();
  await expect(page.getByRole("dialog").locator("blockquote")).toHaveText(response.evidence[0].quote);
});
