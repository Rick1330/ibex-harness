import { expect, test } from '@playwright/test'
import { waitHydrated } from './helpers'

test('display choice survives navigation and the GitHub link opens the project', async ({ page }) => {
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

test('a failed display save remains visible until a successful retry', async ({ page }) => {
  await page.addInitScript(() => {
    const write = Object.getOwnPropertyDescriptor(Storage.prototype, 'setItem')
    if (!write) throw new Error('Storage.setItem is unavailable')
    Storage.prototype.setItem = function (key, value) {
      if (key === 'ibex-theme') {
        Object.defineProperty(Storage.prototype, 'setItem', write)
        throw new DOMException('Storage blocked', 'QuotaExceededError')
      }
      Reflect.apply(write.value, this, [key, value])
    }
  })
  await page.goto('/')
  await waitHydrated(page)
  await page.locator('#allow-settings').click()
  await expect(page.locator('.preference-panel output')).toContainText('blocked')
  await page.locator('#allow-settings').click()
  await expect(page.locator('#preference-heading')).toBeHidden()
  expect(await page.evaluate(() => localStorage.getItem('ibex-preferences'))).toBe('allow')
})

test('group separators do not trap keyboard navigation', async ({ page }) => {
  await page.goto('/demo/#sessions')
  await waitHydrated(page)
  await page.getByLabel('Group by', { exact: true }).selectOption('Status')
  const before = page.locator('a.line:has(+ .group-label)').first()
  const after = page.locator('a.line + .group-label + a.line').first()
  await before.press('ArrowDown')
  await expect(after).toBeFocused()
  await after.press('ArrowUp')
  await expect(before).toBeFocused()
})

test('a turn link reveals the requested message even after filtering', async ({ page }) => {
  await page.goto('/demo/#session-conversation/7c3f9e21')
  await waitHydrated(page)
  await page.getByLabel('Find in conversation').fill('absent phrase')
  await expect(page.getByText('No matching turns.', { exact: false })).toBeVisible()
  await page.evaluate(() => { location.hash = 'session-conversation/7c3f9e21/turn-3' })
  await expect(page.locator('#turn-2')).toBeFocused()
})

test('evidence separates traces, delivery failures and store receipts', async ({ page }) => {
  await page.goto('/demo/#evidence')
  await waitHydrated(page)
  await expect(page.getByRole('link', { name: 'Inspect trace' })).toHaveAttribute('href', '#run-detail/c41d09aa')
  await page.getByRole('link', { name: 'Investigate delivery' }).click()
  await expect(page.locator('.inspector')).toContainText('schema mismatch')
  await page.locator('.tabs a[href="#erasure-receipt"]').click()
  await expect(page.locator('.receipt')).toContainText('3 of 4 stores confirmed')
  await expect(page.locator('.inspector')).toContainText('212 analytics rows')
  await page.locator('.stores a[href$="/postgres"]').click()
  await expect(page.locator('.inspector')).toContainText('14 memories')
  await expect(page.locator('.inspector')).not.toContainText('212 analytics rows')
  await page.reload()
  await expect(page.locator('.inspector')).toContainText('14 memories')
})

test('the Docs keyboard shortcut keeps the shared and saved theme in sync', async ({ page }) => {
  await page.emulateMedia({ colorScheme: 'light' })
  await page.goto('/docs')
  await waitHydrated(page)
  await page.locator('#allow-settings').click()
  await page.keyboard.press('d')
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  await expect(page.locator('html')).toHaveClass(/\bdark\b/)
  await page.reload()
  await waitHydrated(page)
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
})

test('closing preferences restores keyboard focus to the footer', async ({ page }) => {
  await page.goto('/')
  await waitHydrated(page)
  await page.locator('#decline-settings').click()
  const opener = page.getByRole('button', { name: 'Privacy & browser storage' })
  await opener.scrollIntoViewIfNeeded()
  await expect(opener).toBeEnabled()
  await opener.press('Enter')
  await expect(page.locator('.preference-panel')).toBeFocused()
  await page.locator('#allow-settings').press('Enter')
  await expect(opener).toBeFocused()
})

test('reselecting the active receipt reveals a filtered store', async ({ page }) => {
  await page.goto('/demo/#erasure-receipt/postgres')
  await waitHydrated(page)
  await page.getByRole('searchbox', { name: 'Search erasure-receipt' }).fill('ClickHouse')
  await expect(page.locator('.inspector')).toContainText('212 analytics rows')
  await page.locator('.stores').getByRole('link', { name: /Postgres/ }).click()
  await expect(page.locator('.inspector')).toContainText('14 memories')
})

for (const route of ['/', '/docs', '/blog', '/benchmarks', '/releases', '/product', '/community', '/demo/#overview']) {
  test('both search shortcuts open one usable dialog on ' + route, async ({ page }) => {
    await page.addInitScript(() => { localStorage.setItem('ibex-preferences', 'decline') })
    await page.goto(route)
    await waitHydrated(page)
    await expect(page.locator('[data-search-ready="true"]')).toBeVisible()
    const dialog = page.getByRole('dialog')
    for (const key of ['Control+k', 'Meta+k']) {
      await page.keyboard.press(key)
      await expect(dialog).toBeVisible()
      await expect(dialog.locator('input').first()).toBeFocused()
      await page.keyboard.press('Escape')
      await expect(dialog).toBeHidden()
    }
    if (route === '/docs') {
      await page.keyboard.press('Control+k')
      await dialog.locator('input').first().fill('quickstart')
      await dialog.getByText(/quickstart/i).first().click()
      await expect(page).toHaveURL(/getting-started\/quickstart/)
    }
  })
}

test('the Console tour follows scroll in both directions and lets visitors opt out', async ({ page }) => {
  await page.addInitScript(() => { localStorage.setItem('ibex-preferences', 'decline') })
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.emulateMedia({ reducedMotion: 'no-preference' })
  await page.goto('/')
  await waitHydrated(page)
  const track = page.locator('#tour .track')
  const seek = (ratio: number) => track.evaluate((el, fraction) => {
    const panel = el.querySelector<HTMLElement>('.tour-panel')
    if (!panel) throw new Error('Missing tour panel')
    const top = el.getBoundingClientRect().top + window.scrollY - Number.parseFloat(getComputedStyle(panel).top)
    window.scrollTo({ top: top + (el.clientHeight - panel.offsetHeight) * fraction, behavior: 'instant' })
  }, ratio)
  await seek(0.95)
  await expect(page.locator('#tour-5')).toHaveAttribute('aria-selected', 'true')
  const evidence = page.locator('#tour-5')
  await page.keyboard.press('Shift')
  await evidence.focus()
  await expect(evidence).toBeFocused()
  await seek(0.4)
  await expect(evidence).toHaveAttribute('aria-selected', 'true')
  await evidence.blur()
  await seek(0.41)
  await expect(page.locator('#tour-2')).toHaveAttribute('aria-selected', 'true')
  await page.getByRole('button', { name: 'Skip scroll tour' }).click()
  await expect(track).toHaveClass(/manual/)
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await expect(page.locator('.scroll-toggle')).toBeHidden()
  await expect(page.locator('#how-it-works .effect').first()).toHaveCSS('animation-name', 'none')
})

test('pausing and resuming controls all three request diagrams', async ({ page }) => {
  await page.addInitScript(() => { localStorage.setItem('ibex-preferences', 'decline') })
  await page.emulateMedia({ reducedMotion: 'no-preference' })
  await page.goto('/')
  await waitHydrated(page)
  const control = page.locator('#how-it-works .motion')
  const effects = page.locator('#how-it-works .effect')
  await expect(effects).toHaveCount(8)
  await expect(control).toHaveAccessibleName('Pause request animation')
  await control.click()
  await expect(control).toHaveAccessibleName('Play request animation')
  for (const effect of await effects.all()) await expect(effect).toHaveCSS('animation-play-state', 'paused')
  await control.click()
  await expect(control).toHaveAccessibleName('Pause request animation')
  for (const effect of await effects.all()) await expect(effect).toHaveCSS('animation-play-state', 'running')
})

test('the site header keeps the document and theme when switching sections', async ({ page }) => {
  await page.addInitScript(() => { localStorage.setItem('ibex-preferences', 'allow'); localStorage.setItem('ibex-theme', 'dark') })
  await page.emulateMedia({ colorScheme: 'dark' })
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/')
  await waitHydrated(page)
  const start = await page.evaluate(() => performance.timeOrigin)
  for (const path of ['/docs', '/blog', '/releases', '/community', '/']) {
    await page.locator(`.site-top header a[href="${path}"]`).first().click()
    await expect.poll(() => new URL(page.url()).pathname).toBe(path)
    await expect(page.locator('.site-top header')).toHaveCount(1)
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
    expect(await page.evaluate(() => performance.timeOrigin)).toBe(start)
  }
  await expect(page.locator('#tour picture')).toBeVisible()
})

test('the Console preview opens a detailed view and returns focus', async ({ page }) => {
  await page.addInitScript(() => { localStorage.setItem('ibex-preferences', 'decline') })
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/#tour')
  await waitHydrated(page)
  const preview = page.getByRole('button', { name: 'Enlarge Sessions preview' })
  await preview.click()
  const dialog = page.getByRole('dialog', { name: 'Sessions preview' })
  await expect(dialog).toBeVisible()
  await expect(dialog.getByRole('img')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(dialog).toBeHidden()
  await expect(preview).toBeFocused()
})

test('the Console keeps the explanation beside the preview on desktop', async ({ page }) => {
  await page.addInitScript(() => { localStorage.setItem('ibex-preferences', 'decline') })
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/#tour')
  await waitHydrated(page)
  const preview = page.getByRole('button', { name: 'Enlarge Sessions preview' })
  const heading = page.getByRole('heading', { name: 'How did the agent know the address?' })
  const left = await preview.evaluate(el => el.getBoundingClientRect().left)
  expect.soft(await heading.evaluate(el => el.getBoundingClientRect().right)).toBeLessThan(left)
  expect.soft(await preview.evaluate(el => el.clientWidth)).toBeGreaterThan(880)
  expect.soft(await preview.evaluate(el => el.clientWidth)).toBeLessThan(1000)
  await expect.soft(page.getByRole('link', { name: 'Read the conversation' })).toHaveAttribute('href', '/demo/#session-conversation/7c3f9e21/turn-2')
})

test.describe('same-page navigation', () => {
  for (const width of [390, 1440]) {
    test(`selecting the current product closes menus at ${width}px`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 })
      await page.addInitScript(() => { localStorage.setItem('ibex-preferences', 'decline') })
      await page.goto('/product')
      await waitHydrated(page)
      const menu = page.locator('#menu')
      if (width === 390) await menu.click()
      const product = page.locator('button[aria-controls="products"]')
      await product.click()
      await page.locator('#products a[href="/product"]').click()
      await expect(product).toHaveAttribute('aria-expanded', 'false')
      await expect(menu).toHaveAttribute('aria-expanded', 'false')
      await expect(page.locator('#products')).toBeHidden()
    })
  }
})
