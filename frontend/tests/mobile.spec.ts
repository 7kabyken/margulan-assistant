import { devices, expect, test } from "@playwright/test";
import { document as fixtureDocument, login, question, response, useFixtures } from "./fixtures";

test.use({ ...devices["iPhone 13"], defaultBrowserType: "chromium" });

test("390px mobile layout fits chat, browser dialogs and knowledge base without horizontal overflow", async ({ page }) => {
  await useFixtures(page);
  await page.route("**/api/v1/chat", route => route.fulfill({ json: response }));
  await page.route("**/api/v1/documents", route => route.fulfill({ json: { total: 1, items: [fixtureDocument] } }));
  const noOverflow = () => expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Чем могу помочь?" })).toBeVisible();
  await noOverflow();
  await question(page, "Вопрос с длинным словом " + "а".repeat(144));
  const cite = page.getByRole("button", { name: "Открыть доказательство 1" });
  await cite.click();
  const drawer = page.getByRole("dialog", { name: "Доказательство" });
  await expect(drawer.locator("blockquote")).toHaveText(response.evidence[0].quote);
  await noOverflow();
  await page.keyboard.press("Escape");
  await expect(drawer).toBeHidden();
  await expect(cite).toBeFocused();
  await page.setViewportSize({ width: 390, height: 470 });
  await expect(page.getByLabel("Вопрос", { exact: true })).toBeInViewport();
  await noOverflow();
  await page.getByRole("button", { name: "Меню" }).click();
  await page.getByRole("link", { name: "База знаний" }).click();
  await login(page);
  await expect(page.getByRole("button", { name: fixtureDocument.title })).toBeVisible();
  await noOverflow();
});
