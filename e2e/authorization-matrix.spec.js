const {test, expect} = require('@playwright/test');
const AxeBuilder = require('@axe-core/playwright').default;
const {execFileSync} = require('node:child_process');

async function inspect(page, info, name) {
  const report = await new AxeBuilder({page}).include('.erp-workspace')
    .withTags(['wcag2a','wcag2aa','wcag21aa','wcag22aa']).analyze();
  expect(report.violations.map(v => [v.id, v.nodes.map(n => [n.target,n.failureSummary])])).toEqual([]);
  const size = await page.evaluate(() => ({
    content: document.documentElement.scrollWidth,
    screen: window.innerWidth,
  }));
  expect(size.content).toBeLessThanOrEqual(size.screen + 1);
  await page.screenshot({path: info.outputPath(name + '.png')});
}

async function send(page, form) {
  const [response] = await Promise.all([
    page.waitForResponse(r => r.request().isNavigationRequest() && r.request().method() === 'POST'),
    page.locator(form + ' button[type=submit]').click()
  ]);
  expect([302,303]).toContain(response.status());
  await page.waitForLoadState('domcontentloaded');
}

for (const lang of ['fr', 'ar', 'en']) {
  test('Admin Ops | authorizations, evidence and expiry | ' + lang, async ({page, baseURL}, info) => {
    test.setTimeout(90000);
    expect((await page.request.post('/__e2e__/session/admin_ops/')).status()).toBe(204);
    await page.context().addCookies([{name: 'django_language', value: lang, url: baseURL}]);
    const code = 'QA-' + Date.now().toString(36).toUpperCase();
    await page.goto('/erp/planning/resources/new/');
    await page.locator('#id_code').fill(code);
    await page.locator('#id_name').fill('Instrument de démonstration');
    await page.locator('#id_name_en').fill('Demonstration equipment');
    await page.locator('#id_name_ar').fill('جهاز تجريبي');
    await page.locator('#id_kind').selectOption('EQUIPMENT');
    await send(page, '.erp-form');
    const matrix = '/erp/planning/habilitations/matrice/';
    await page.goto('/dashboard/ops/');
    await page.locator('a.btn[href="' + matrix + '"]').click();
    await expect(page.locator('html')).toHaveAttribute('lang',lang);
    await inspect(page,info,'matrix');
    await page.locator('#id_device').fill(code);
    await Promise.all([
      page.waitForURL(url => url.searchParams.get('device') === code, {waitUntil: 'domcontentloaded'}),
      page.locator('#matrix-filter button[type=submit]').click()
    ]);
    await expect(page.locator('.matrix-window thead th')).toHaveCount(2);
    const link = page.locator('a.matrix-cell.ac-none').first();
    await expect(link).toBeVisible();
    const who = await link.locator('..').locator('..').locator('th').innerText();
    await link.click();
    await page.locator('#id_reason').fill('QA / ' + code);
    await page.locator('#id_valid_until').fill(new Date(Date.now()+4*86400000).toISOString().slice(0,10));
    await send(page, '#decision');
    await expect(page.locator('#id_device')).toHaveValue(code);
    await expect(page.locator('a.matrix-cell.ac-urgent')).toHaveCount(1);
    await expect(page.locator('tr:has(a.ac-urgent) th')).toHaveText(who, {useInnerText:true});
    await inspect(page,info,'valid');
    await page.locator('.matrix-meta a[href*="AUTHORIZATION_EXPIRY"]').click();
    await expect(page.locator('.erp-workspace')).toContainText(code);
    await page.goto(matrix + '?state=soon&device=' + code);
    await page.locator('a.matrix-cell.ac-urgent').click();
    await page.locator('.erp-workspace a[href*="/pieces/"]').first().click();
    const pdf = execFileSync('python', ['-c', 'import sys,io; from pypdf import PdfWriter; pdf=PdfWriter(); pdf.add_blank_page(120,120); stream=io.BytesIO(); pdf.write(stream); sys.stdout.buffer.write(stream.getvalue())']);
    await page.locator('#id_title').fill('QA ' + code);
    await page.locator('#id_file').setInputFiles({name:'QA.pdf', mimeType:'application/pdf', buffer:pdf});
    await send(page, '#evidence');
    await expect(page.locator('.authorization-row h3')).toHaveText('QA ' + code);
    const download = await page.locator('.authorization-row a[href*="/pieces/document/"]').getAttribute('href');
    const downloaded = await page.request.get(download);
    expect(downloaded.status()).toBe(200);
    expect((await downloaded.body()).equals(pdf)).toBeTruthy();
    await inspect(page,info,'evidence');
    await page.goto(matrix + '?device=' + code);
    await page.locator('a.matrix-cell.ac-urgent').click();
    await page.locator('#id_reason').fill('QA close ' + code);
    await send(page, '#decision');
    await expect(page.locator('a.matrix-cell.ac-revoked')).toHaveCount(1);
    await expect(page.locator('.matrix-metrics .ac-soon strong')).toHaveText('0');
  });
}
