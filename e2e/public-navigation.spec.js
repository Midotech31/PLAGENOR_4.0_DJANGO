const { test, expect } = require('@playwright/test');

test.use({ javaScriptEnabled: false });

for (const [lang, width] of [['fr', 390], ['en', 820], ['ar', 320], ['fr', 1280]]) {
  test(`public links and languages are fully visible and keyboard accessible at ${width}px (${lang})`, async ({ page, context }) => {
    await page.setViewportSize({ width, height: 700 });
    await context.addCookies([{ name: 'django_language', value: lang, domain: '127.0.0.1', path: '/' }]);
    const service = '/service/EGTP-Illumina-Microbial-WGS/';
    await page.goto(service);
    await expect(page.locator('html')).toHaveAttribute('dir', lang === 'ar' ? 'rtl' : 'ltr');
    const nav = page.locator('.public-nav');
    for (const path of ['/contact/', '/accounts/login/', '/accounts/register/']) {
      await expect(nav.locator(`a[href="${path}"]`)).toBeVisible();
    }
    const languages = nav.locator('button[name=language]');
    await expect(languages).toHaveCount(3);
    await expect(nav.locator(`button[value="${lang}"]`)).toHaveAttribute('aria-pressed', 'true');
    // Check before tabbing: focus can scroll a clipped item into view.
    const controls = await nav.locator('a, button').all();
    for (const item of controls) await expect(item).toBeInViewport({ ratio: 0.99, timeout: 1200 });
    await page.keyboard.press('Tab');
    await expect(page.locator('.skip-link')).toBeFocused();
    for (const item of controls) {
      await page.keyboard.press('Tab');
      await expect(item).toBeFocused();
    }
    const target = lang === 'ar' ? 'fr' : 'ar';
    await nav.locator(`button[value="${target}"]`).press('Enter');
    await expect(page.locator('html')).toHaveAttribute('lang', target);
    expect(new URL(page.url()).pathname).toBe(service);
  });
}
