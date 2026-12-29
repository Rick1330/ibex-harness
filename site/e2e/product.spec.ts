import { expect, test } from '@playwright/test'
import { waitHydrated } from './helpers'

test('display choice survives navigation and the star link opens the project', async ({ page }) => {
  await page.goto('/')
  await waitHydrated(page)
  await page.locator('#decline-settings').click()
  await expect(page.locator('header .git')).toHaveAttribute('href', 'https://github.com/Rick1330/ibex-harness')
  await page.goto('/docs')
  await waitHydrated(page)
  await expect(page.locator('#preference-heading')).toBeHidden()
  expect(await page.evaluate(() => localStorage.getItem('ibex-theme'))).toBeNull()
})

test('switching coding agents closes the previous instructions', async ({ page }) => {
  await page.goto('/')
  await waitHydrated(page)
  await page.locator('#allow-settings').click()
  for (const name of ['Codex', 'Cursor', 'Claude Code']) {
    await page.locator('.modes').getByRole('button', { name }).click()
    await expect(page.locator('#task-0')).toBeHidden()
    await page.locator('.task .expand').first().click()
    await expect(page.locator('#task-0')).toContainText(name)
  }
  await page.reload()
  await waitHydrated(page)
  await expect(page.locator('#preference-heading')).toBeHidden()
})

test('small screens can browse documentation without horizontal scrolling', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 800 })
  await page.goto('/docs')
  await waitHydrated(page)
  await page.locator('#decline-settings').click()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320)
  await page.locator('#menu').click()
  await page.getByText('Browse documentation').click()
  await expect(page.locator('.docs-menu a[href="/docs/getting-started/quickstart"]').first()).toBeVisible()
})
