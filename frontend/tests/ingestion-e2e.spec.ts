import { expect, test } from "@playwright/test";
import { login, question } from "./fixtures";

test("uploads through FastAPI and answers with the newly indexed citation", async ({ page, request }) => {
  test.skip(process.env.RUN_INGESTION_E2E !== "1", "Requires the isolated FastAPI fixture on port 8000");
  const fixtureResponse = await request.get("/api/v1/test-only/browser-fixture");
  expect(fixtureResponse.ok()).toBe(true);
  const { row, file } = await fixtureResponse.json();
  const query = "Сколько минут длится один академический час?";

  await page.goto("/");
  await question(page, query);
  await expect(page.locator("article.answer").last()).toContainText("Недостаточно данных");
  await page.getByRole("link", { name: "База знаний" }).click();
  await login(page, "test");
  await page.getByRole("button", { name: "Добавить документ" }).click();
  const form = page.getByRole("dialog", { name: "Добавить документ" });
  await form.getByLabel(/Файл/).setInputFiles({
    name: "fixture.txt", mimeType: "text/plain", buffer: Buffer.from(file),
  });
  await form.getByLabel("Название").fill(row.title);
  await form.getByLabel("Официальный URL").fill(row.url);
  await form.getByLabel(/Подтверждаю допустимость/).check();
  const [accepted] = await Promise.all([
    page.waitForResponse(response => response.url().endsWith("/api/v1/documents") && response.request().method() === "POST"),
    form.getByRole("button", { name: "Загрузить" }).click(),
  ]);
  expect(accepted.status()).toBe(202);
  expect((await accepted.json()).status).toBe("uploaded");
  await expect(page.getByRole("dialog", { name: "Документ" }).getByRole("status")).toHaveText("Готов");

  await page.goto("/");
  await question(page, query);
  await expect(page.locator("article.answer").last()).toContainText("50 минутам");
  await page.getByRole("button", { name: "Открыть доказательство 1" }).click();
  const evidence = page.getByRole("complementary", { name: "Источники" });
  await expect(evidence.getByRole("heading", { name: row.title })).toBeVisible();
  await evidence.getByText("Полный фрагмент").click();
  const quote = evidence.locator("blockquote");
  await expect(quote).toContainText("50 минутам");
  await expect(evidence.locator("mark")).toHaveText(await quote.innerText());
  await expect(evidence.getByRole("link", { name: "Открыть первоисточник" })).toHaveAttribute("href", row.url);

  const denied = await request.post("/api/v1/chat", { data: { question: query, include_debug: true } });
  expect(denied.status()).toBe(401);
  await page.getByText("RAG Inspector", { exact: true }).click();
  await page.getByLabel("Операторский токен").fill("test");
  await page.getByRole("button", { name: "Включить диагностику" }).click();
  const diagnosticReply = page.waitForResponse(reply => reply.url().endsWith("/api/v1/chat"));
  await question(page, query);
  const reply = await diagnosticReply;
  expect(reply.status()).toBe(200);
  const { debug } = await reply.json();
  expect(debug.original_question).toBe(query);
  expect(debug.gemini_http_attempts).toBe(0);
  expect(debug.retrieval.candidates[0].score).toBeCloseTo(1);
  const inspector = page.locator("article .inspector").last();
  await inspector.getByText("Диагностика ответа").click();
  await expect(inspector.getByText("Пройдена")).toHaveCount(2);
  await inspector.getByText("Текст в контексте").click();
  await expect(inspector.getByText(debug.retrieval.selected_context[0].text)).toBeVisible();
});
