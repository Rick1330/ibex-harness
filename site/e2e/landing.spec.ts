import { expect, test } from '@playwright/test'
import { waitHydrated } from './helpers'

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => { localStorage.setItem('ibex-preferences', 'decline') })
})

test.describe('request inspector', () => {
  test('switches between request, context, and trace panels', async ({ page }) => {
    await page.goto('/product')
    await waitHydrated(page)

    const harness = page.locator('.harness-console')
    const request = harness.getByRole('tab', { name: /Request/ })
    const context = harness.getByRole('tab', { name: /Context/ })
    const trace = harness.getByRole('tab', { name: /Trace/ })

    await expect(request).toHaveAttribute('aria-selected', 'true')
    await expect(harness.getByText('/v1/chat/completions')).toBeVisible()

    await context.click()
    await expect(context).toHaveAttribute('aria-selected', 'true')
    await expect(harness.getByText('14 Pine St, Floor 3')).toBeVisible()
    await expect(harness.getByText('2,310 / 4,096 context tokens')).toBeVisible()

    await trace.click()
    await expect(trace).toHaveAttribute('aria-selected', 'true')
    await expect(harness.getByText('From recall to reroute')).toBeVisible()
    await expect(harness.getByText('trace.write')).toBeVisible()
  })

  test('supports keyboard navigation between tabs', async ({ page }) => {
    await page.goto('/product')
    await waitHydrated(page)

    const harness = page.locator('.harness-console')
    const request = harness.getByRole('tab', { name: /Request/ })
    const context = harness.getByRole('tab', { name: /Context/ })
    const trace = harness.getByRole('tab', { name: /Trace/ })

    await request.focus()
    await request.press('ArrowRight')
    await expect(context).toBeFocused()

    await context.press('End')
    await expect(trace).toBeFocused()
  })

  test('code examples expose readable syntax highlighting and copy controls', async ({ page }) => {
    await page.goto('/product')
    await waitHydrated(page)

    const code = page.locator('#drop-in .landing-code')
    const tabs = code.getByRole('tab')

    await expect(tabs.first()).toHaveAttribute('aria-selected', 'true')
    await expect(code.locator('.landing-code-token--command').first()).toHaveText('curl')
    await expect(code.locator('.landing-code-token--keyword').first()).toHaveText('POST')
    await expect(code.locator('.landing-code-token--string').first()).toBeVisible()
    await expect(code.getByRole('button', { name: /Copy curl example/ })).toBeVisible()

    await tabs.filter({ hasText: 'TypeScript' }).click()
    await expect(code.locator('.landing-code-token--keyword').first()).toHaveText('const')
    await expect(code.locator('.landing-code-token--function').first()).toHaveText('fetch')
  })
})

test.describe('copy controls', () => {
  test('copies the request example', async ({ page, context }) => {
    await context.grantPermissions(['clipboard-read', 'clipboard-write'])
    await page.goto('/product')
    await waitHydrated(page)

    const button = page.locator('.console-copy')
    await expect(button).toContainText('Copy')
    await button.click()
    await expect(button).toContainText('Copied')
    await expect(button).toHaveAttribute('aria-label', 'Request example copied')

    const copied = await page.evaluate(() => navigator.clipboard.readText())
    expect(copied).toContain('Authorization: Bearer $IBEX_TEST_PAT')
    expect(copied).toContain('X-IBEX-Agent-ID: $IBEX_TEST_AGENT_ID')
  })

  test('announces when quickstart commands cannot be copied', async ({ page }) => {
    await page.goto('/product')
    await waitHydrated(page)
    await page.evaluate(() => {
      Object.defineProperty(navigator, 'clipboard', {
        configurable: true,
        value: { writeText: () => Promise.reject(new Error('clipboard unavailable')) },
      })
    })

    const button = page.locator('#quickstart .landing-code-copy')
    await button.click()

    await expect(button).toContainText('Copy failed')
    await expect(button).toHaveAttribute('aria-label', 'Copy failed; select commands manually')
    await expect(page.locator('#quickstart .landing-code-sr')).toHaveText('Could not copy commands. Select them manually.')

    await page.evaluate(() => {
      Object.defineProperty(navigator, 'clipboard', {
        configurable: true,
        value: { writeText: () => Promise.resolve() },
      })
    })
    await button.click()

    await expect(button).toContainText('Copied')
    await expect(button).toHaveAttribute('aria-label', 'Copied quickstart commands')
  })
})

test.describe('landing page', () => {
  test('landing field stays on the landing page only', async ({ page }) => {
    await page.goto('/')

    await expect(page.locator('body')).toHaveClass(/landing-page/)
    await expect(page.locator('.site-top header')).toHaveCSS('background-color', 'rgb(248, 247, 242)')

    await page.getByRole('link', { name: 'Docs' }).first().click()
    await expect(page).toHaveURL(/\/docs/)

    await expect(page.locator('body')).not.toHaveClass(/landing-page/)
    await expect(page.locator('.site-top header')).toBeVisible()
  })

  test('search is scoped to the landing page', async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 })
    await page.goto('/')
    await waitHydrated(page)

    await page.getByRole('button', { name: /search/i }).first().click()

    const dialog = page.getByRole('dialog', {name:'Search the site'})
    await expect(dialog).toBeVisible()

    const background = await dialog.evaluate(el => getComputedStyle(el).backgroundColor)
    expect(background).not.toBe('rgb(216, 255, 79)')

    await dialog.getByRole('searchbox').fill('quickstart')
    await expect(dialog.getByText('Run it locally')).toBeVisible()
    await expect(dialog.getByText('Architecture overview')).toHaveCount(0)
  })

  test('mobile landing does not overflow horizontally', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 })
    await page.goto('/')

    await expect(page.locator('#tour')).toBeVisible()

    const overflow = await page.evaluate(() =>
      document.documentElement.scrollWidth - document.documentElement.clientWidth,
    )
    expect(overflow).toBeLessThanOrEqual(1)
  })
})
