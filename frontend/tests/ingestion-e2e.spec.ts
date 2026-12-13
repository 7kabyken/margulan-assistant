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
});
