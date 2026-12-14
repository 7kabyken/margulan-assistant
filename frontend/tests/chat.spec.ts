import { expect, test } from "@playwright/test";
import { error, health, question, refusal, response, useFixtures } from "./fixtures";

test.beforeEach(async ({ page }) => { await useFixtures(page); });

test("sends Unicode questions, supports Shift+Enter, and renders grounded text once", async ({ page }) => {
  await page.route("**/api/v1/chat", async route => {
    expect(route.request().method()).toBe("POST");
    expect(route.request().headers()["x-operator-token"]).toBeUndefined();
    expect(route.request().postDataJSON()).toEqual({ question: "Первая строка\nВторая строка", history: [] });
    await route.fulfill({ json: response });
  });
  await page.goto("/");
  const input = page.getByLabel("Вопрос", { exact: true });
  await input.fill("Первая строка");
  await input.press("Shift+Enter");
  await input.pressSequentially("Вторая строка");
  await expect(page.locator(".user-message")).toHaveCount(0);
  await input.press("Enter");
  await expect(page.getByText("Ответ по источникам")).toBeVisible();
  await expect(page.getByText("Фраза из тестового ответа.", { exact: false })).toHaveCount(1);
  await expect(page.getByText("По документам корпуса.", { exact: false })).toBeVisible();
  await expect(page.getByText("План действий")).toHaveCount(0);
});

test("enforces the contract limit by code points and sends at most eight prior context messages", async ({ page }) => {
  const requests: { question: string; history: { role: string; content: string }[] }[] = [];
  await page.route("**/api/v1/chat", async route => {
    requests.push(route.request().postDataJSON());
    await route.fulfill({ json: response });
  });
  await page.goto("/");
  const input = page.getByLabel("Вопрос", { exact: true });
  await input.fill("🧪".repeat(2001));
  await expect(page.getByText("Максимум 2000 символов")).toBeVisible();
  await expect(page.getByRole("button", { name: /Отправить/ })).toBeDisabled();
  await question(page, "🧪".repeat(2000));
  await expect(page.getByText("Ответ по источникам")).toHaveCount(1);
  for (let index = 1; index <= 9; index++) {
    await question(page, "Вопрос " + index);
    await expect(page.getByText("Ответ по источникам")).toHaveCount(index + 1);
  }
  expect(Array.from(requests[0].question)).toHaveLength(2000);
  expect(requests[9].history).toEqual(Array.from({ length: 8 }, (_, index) =>
    ({ role: "user", content: "Вопрос " + (index + 1) })));
});

test("shows insufficient context as a domain response and keeps missing information", async ({ page }) => {
  await page.route("**/api/v1/chat", route => route.fulfill({ json: refusal }));
  await page.goto("/");
  await question(page, "Как подать апелляцию?");
  await expect(page.getByText("Недостаточно данных")).toBeVisible();
  await expect(page.getByText("Срок подачи", { exact: true })).toBeVisible();
  await expect(page.getByRole("alert")).toHaveCount(0);
  await expect(page.getByRole("button", { name: /Открыть доказательство/ })).toHaveCount(0);
});

test("renders partial, conflicting and clarification responses with follow-up context", async ({ page }) => {
  const clarify = "Уточните форму обучения?";
  const dispatch = [
    { ...refusal, status: "clarification_required", answer: "Нужно уточнение.", clarification_question: clarify },
    { ...response, status: "partial_answer", missing_information: ["Общий срок"] },
    { ...response, status: "conflicting_sources" },
  ];
  let count = 0;
  await page.route("**/api/v1/chat", async route => {
    if (count === 1) expect(route.request().postDataJSON().history).toEqual([
      { role: "user", content: "Уточнение" }, { role: "assistant", content: clarify },
    ]);
    await route.fulfill({ json: dispatch[count++] });
  });
  await page.goto("/");
  await question(page, "Уточнение");
  await expect(page.getByText(clarify)).toBeVisible();
  await question(page, "Очная");
  await expect(page.getByText("Частичный ответ")).toBeVisible();
  await expect(page.getByText("Общий срок")).toBeVisible();
  await question(page, "А какие есть исключения?");
  await expect(page.getByText("Источники расходятся")).toBeVisible();
});

test("displays technical failures and retries the same turn only when the API permits", async ({ page }) => {
  let count = 0;
  await page.route("**/api/v1/chat", async route => {
    expect(route.request().postDataJSON().question).toBe("Вопрос");
    const index = count++;
    if (index === 0) await route.fulfill({ status: 504, json: error("gemini_timeout", true) });
    else if (index === 1) await route.fulfill({ status: 502, json: error("invalid_model_output") });
    else throw new Error("Unexpected chat attempt");
  });
  await page.goto("/");
  await question(page, "Вопрос");
  await expect(page.getByRole("alert")).toContainText("не дождался");
  await page.getByRole("button", { name: "Повторить" }).click();
  await expect(page.getByRole("alert")).toContainText("не смог проверить");
  await expect(page.getByRole("button", { name: "Повторить" })).toHaveCount(0);
  await expect(page.locator(".user-message")).toHaveCount(1);
});

test("network failure is retryable and separate from a refusal", async ({ page }) => {
  await page.route("**/api/v1/chat", route => route.abort("internetdisconnected"));
  await page.goto("/");
  await question(page, "Вопрос");
  await expect(page.getByRole("alert")).toContainText("Нет соединения с API");
  await expect(page.getByRole("button", { name: "Повторить" })).toBeVisible();
});

test("shows HTTP 503 health data and distinguishes Gemini configuration from local health", async ({ page }) => {
  await page.route("**/api/v1/health", route => route.fulfill({
    status: 503, json: { ...health, status: "degraded", sqlite: "error", ready_documents: 0 },
  }));
  await page.goto("/");
  await page.getByText("Сбой локальных компонентов").click();
  await expect(page.getByText("Недоступно", { exact: true })).toBeVisible();
  await expect(page.getByText("Ключ Gemini")).toBeVisible();
  await expect(page.getByText("Настроен", { exact: true })).toBeVisible();
  await expect(page.getByText(/В базе:/)).toHaveCount(0);
});

test("aborts the browser request and can start a new conversation", async ({ page }) => {
  await page.route("**/api/v1/chat", () => {});
  await page.goto("/");
  const requested = page.waitForRequest("**/api/v1/chat");
  await question(page, "Медленный запрос");
  await requested;
  await expect(page.getByText(/Ожидаем ответ/)).toBeVisible();
  const stopped = page.waitForEvent("requestfailed", request => request.url().endsWith("/api/v1/chat"));
  await page.getByRole("button", { name: "Остановить ожидание" }).click();
  expect((await stopped).failure()?.errorText).toBe("net::ERR_ABORTED");
  await expect(page.getByText(/Сервер ещё может обрабатывать вопрос/)).toBeVisible();
  await page.getByRole("button", { name: "Новый диалог" }).click();
  await expect(page.getByRole("heading", { name: "Чем могу помочь?" })).toBeVisible();
  await expect(page.getByLabel("Вопрос", { exact: true })).toBeFocused();
});

test("locks duplicate submissions and ignores a late response after stopping", async ({ page }) => {
  await page.addInitScript(() => {
    const originalFetch = window.fetch;
    window.fetch = (input, init) => typeof input === "string" && input.endsWith("/chat")
      ? originalFetch(input, { ...init, signal: undefined }) : originalFetch(input, init);
  });
  let release!: () => void;
  const delayed = new Promise<void>(resolve => { release = resolve; });
  const requests: string[] = [];
  await page.route("**/api/v1/chat", async route => {
    const text = route.request().postDataJSON().question;
    requests.push(text);
    if (text === "Первый") await delayed;
    await route.fulfill({ json: { ...response, claims: [], answer: "Ответ: " + text } });
  });
  await page.goto("/");
  const first = page.waitForRequest("**/api/v1/chat");
  await question(page, "Первый");
  await first;
  await question(page, "Дубликат");
  await expect(page.locator(".user-message")).toHaveCount(1);
  await page.getByRole("button", { name: "Остановить ожидание" }).click();
  await question(page, "Второй");
  await expect(page.getByText("Ответ: Второй")).toBeVisible();
  const late = page.waitForResponse(response => response.request().postDataJSON()?.question === "Первый");
  release();
  const lateResponse = await late;
  await lateResponse.finished();
  expect(requests).toEqual(["Первый", "Второй"]);
  await expect(page.getByText("Ответ: Первый")).toHaveCount(0);
  await expect(page.getByText("Ожидание остановлено.", { exact: false })).toBeVisible();
});

test("opens the exact quote, its metadata, the code-point highlight and the external source", async ({ page }) => {
  await page.route("**/api/v1/chat", route => route.fulfill({ json: response }));
  await page.goto("/");
  await question(page, "Докажи");
  const cite = page.getByRole("button", { name: "Открыть доказательство 1" });
  await cite.click();
  const panel = page.getByRole("complementary", { name: "Источники" });
  await expect(panel.getByRole("heading", { name: response.sources[0].title })).toBeVisible();
  for (const value of ["3–4", "2.1", "Редакция для тестов", "Актуальность проверена"]) {
    await expect(panel.getByText(value, { exact: true })).toBeVisible();
  }
  await expect(panel.locator("blockquote")).toHaveText(response.evidence[0].quote);
  await panel.getByText("Полный фрагмент", { exact: true }).click();
  await expect(panel.locator(".fragment p")).toHaveText(response.sources[0].text);
  await expect(panel.locator("mark")).toHaveText(response.evidence[0].quote);
  const link = panel.getByRole("link", { name: /Открыть первоисточник/ });
  await expect(link).toHaveAttribute("href", "https://example.org/primary");
  await expect(link).toHaveAttribute("rel", "noopener noreferrer");
  await panel.getByRole("button", { name: /К списку источников/ }).click();
  await expect(cite).toBeFocused();
});

test("omits invalid source links and unknown metadata", async ({ page }) => {
  await page.route("**/api/v1/chat", route => route.fulfill({ json: {
    ...response, sources: [{ ...response.sources[0], url: "//example.org/unsafe", page_start: null, page_end: null,
      clause: null, version: null, temporal_status: "unknown" }],
  } }));
  await page.goto("/");
  await question(page, "Докажи");
  await page.getByRole("button", { name: /Открыть доказательство/ }).click();
  const panel = page.getByRole("complementary", { name: "Источники" });
  await expect(panel.getByText("Актуальность не подтверждена")).toBeVisible();
  for (const label of ["Страница", "Пункт", "Версия"]) await expect(panel.getByText(label, { exact: true })).toHaveCount(0);
  await expect(panel.getByRole("link")).toHaveCount(0);
});
