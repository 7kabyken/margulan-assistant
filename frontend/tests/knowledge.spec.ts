import { expect, test, type Page } from "@playwright/test";
import { assertOperator, document, error, login, token, useFixtures } from "./fixtures";

test.beforeEach(async ({ page }) => { await useFixtures(page); });

async function listFixture(page: Page) {
  await page.route("**/api/v1/documents", async route => {
    assertOperator(route);
    expect(route.request().method()).toBe("GET");
    await route.fulfill({ json: { total: 1, items: [document] } });
  });
}

async function openUpload(page: Page) {
  await page.goto("/knowledge");
  await login(page);
  await page.getByRole("button", { name: "Добавить документ" }).click();
  const dialog = page.getByRole("dialog", { name: "Добавить документ" });
  await dialog.getByLabel(/Файл/).setInputFiles({
    name: "notice.md", mimeType: "text/markdown", buffer: Buffer.from("# Test fixture"),
  });
  await dialog.getByLabel("Название").fill("Допущенный тестовый документ");
  await dialog.getByLabel("Версия").fill("Версия 2");
  await dialog.getByLabel("Официальный URL").fill("https://example.org/notice");
  return dialog;
}

test("requires and validates an in-memory operator token before exposing document operations", async ({ page }) => {
  let calls = 0;
  await page.route("**/api/v1/documents", route => {
    calls++;
    const allowed = route.request().headers()["x-operator-token"] === token;
    return route.fulfill(allowed ? { json: { total: 1, items: [document] } }
      : { status: 401, json: error("operator_unauthorized") });
  });
  await page.goto("/knowledge");
  await expect(page.getByRole("button", { name: "Добавить документ" })).toHaveCount(0);
  await expect(page.getByRole("table")).toHaveCount(0);
  expect(calls).toBe(0);
  await login(page, "invalid-test-token");
  await expect(page.getByRole("alert")).toContainText("Токен отклонён");
  await login(page);
  await expect(page.getByRole("table")).toBeVisible();
  await page.getByRole("link", { name: "Ассистент" }).click();
  await page.getByRole("link", { name: "База знаний" }).click();
  await expect(page.getByRole("table")).toBeVisible();
  expect(await page.evaluate(() => [Object.keys(localStorage), Object.keys(sessionStorage), location.search])).toEqual([[], [], ""]);
  await page.reload();
  await expect(page.getByRole("heading", { name: "Доступ оператора" })).toBeVisible();
  await expect(page.getByRole("table")).toHaveCount(0);
  expect(calls).toBe(3);
});

test("counts, searches and filters actual loaded records", async ({ page }) => {
  await listFixture(page);
  await page.goto("/knowledge");
  await login(page);
  await expect(page.getByText("Фрагменты готовых").locator("..")).toHaveText("Фрагменты готовых4");
  await expect(page.getByRole("table")).toContainText("Готов");
  await page.getByRole("searchbox", { name: "Поиск" }).fill("АКАДЕМИЧЕСКИЙ");
  await expect(page.getByRole("table")).toBeVisible();
  await page.getByLabel("Категория").selectOption("financial");
  await expect(page.getByText("Подходящих документов нет.")).toBeVisible();
  await page.getByLabel("Категория").selectOption("academic");
  await page.getByLabel("Статус", { exact: true }).selectOption("failed");
  await expect(page.getByText("Подходящих документов нет.")).toBeVisible();
});

test("uploads authorized multipart metadata and polls every 1.5 seconds until ready", async ({ page }) => {
  const uploaded = { ...document, id: "00000000-0000-0000-0000-000000000002",
    title: "Допущенный тестовый документ", status: "uploaded" as const, chunk_count: 0 };
  let uploads = 0;
  let polls = 0;
  await page.route("**/api/v1/documents", async route => {
    assertOperator(route);
    if (route.request().method() === "GET") {
      await route.fulfill({ json: { total: 1, items: [document] } });
      return;
    }
    uploads++;
    const req = route.request();
    expect(req.method()).toBe("POST");
    expect(req.headers()["content-type"]).toMatch(/^multipart\/form-data; boundary=/);
    const data = req.postDataBuffer()!.toString("utf8");
    for (const [field, value] of Object.entries({
      title: uploaded.title, category: "academic", version: "Версия 2", share_original: "false",
      source_url: "https://example.org/notice", processing_authorized: "true",
    })) {
      expect(data).toContain('name="' + field + '"\r\n\r\n' + value + '\r\n');
    }
    expect(data).toContain('name="file"; filename="notice.md"');
    await route.fulfill({ status: 202, json: uploaded });
  });
  await page.route("**/api/v1/documents/" + uploaded.id, async route => {
    assertOperator(route);
    polls++;
    await route.fulfill({ json: { ...uploaded, status: polls === 1 ? "indexing" : "ready", chunk_count: polls === 1 ? 0 : 6 } });
  });
  const upload = await openUpload(page);
  await upload.getByRole("button", { name: "Загрузить" }).click();
  expect(uploads).toBe(0);
  await upload.getByLabel(/Подтверждаю допустимость/).check();
  await page.clock.install();
  await upload.getByRole("button", { name: "Загрузить" }).click();
  const detail = page.getByRole("dialog", { name: "Документ" });
  await expect(detail.getByRole("status")).toHaveText("Файл принят · В очереди");
  expect(uploads).toBe(1);
  await page.clock.runFor(1500);
  await expect(detail.getByRole("status")).toHaveText("Файл принят · Индексируется");
  await page.clock.runFor(1500);
  await expect(detail.getByRole("status")).toHaveText("Готов");
  await page.clock.runFor(4500);
  expect(polls).toBe(2);
  await expect(detail.getByText("6", { exact: true })).toBeVisible();
});

test("stops polling when switching away from a pending document", async ({ page }) => {
  let polls = 0;
  const pending = { ...document, status: "embedding", chunk_count: 0 };
  await page.route("**/api/v1/documents", route => route.fulfill({ json: { total: 1, items: [pending] } }));
  await page.route("**/api/v1/documents/" + document.id, async route => {
    polls++;
    await route.fulfill({ json: pending });
  });
  await page.goto("/knowledge");
  await login(page);
  await page.clock.install();
  await page.getByRole("button", { name: document.title }).click();
  await expect(page.getByRole("dialog").getByRole("status")).toHaveText("Создаются эмбеддинги");
  await expect.poll(() => polls).toBe(1);
  await page.keyboard.press("Escape");
  await page.getByRole("link", { name: "Ассистент" }).click();
  await page.clock.runFor(5000);
  expect(polls).toBe(1);
});

test("keeps the upload form open for a duplicate response", async ({ page }) => {
  await page.route("**/api/v1/documents", route => {
    assertOperator(route);
    return route.request().method() === "GET"
      ? route.fulfill({ json: { total: 1, items: [document] } })
      : route.fulfill({ status: 409, json: error("duplicate_document") });
  });
  const upload = await openUpload(page);
  await upload.getByLabel(/Подтверждаю допустимость/).check();
  await upload.getByRole("button", { name: "Загрузить" }).click();
  await expect(upload.getByRole("alert")).toContainText("Этот файл уже загружен");
  await expect(upload.getByLabel("Название")).toHaveValue("Допущенный тестовый документ");
  await expect(page.getByRole("dialog", { name: "Документ", exact: true })).toHaveCount(0);
});

test("deletes only after an explicit confirmation and refreshes the list", async ({ page }) => {
  let deletes = 0;
  await page.route("**/api/v1/documents", route => route.fulfill({
    json: { total: deletes ? 0 : 1, items: deletes ? [] : [document] },
  }));
  await page.route("**/api/v1/documents/" + document.id, async route => {
    assertOperator(route);
    if (route.request().method() === "DELETE") {
      deletes++;
      await route.fulfill({ status: 204 });
    } else await route.fulfill({ json: document });
  });
  await page.goto("/knowledge");
  await login(page);
  await page.getByRole("button", { name: document.title }).click();
  await page.getByRole("button", { name: "Удалить документ", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "Удалить документ?" })).toBeVisible();
  expect(deletes).toBe(0);
  await page.getByRole("button", { name: "Подтвердить удаление" }).click();
  await expect(page.getByText("Документов пока нет.")).toBeVisible();
  expect(deletes).toBe(1);
});
