const { test, expect } = require('@playwright/test');
const path = require('node:path');
const fs = require('node:fs/promises');
const headers = { 'X-Research-Token': 'playwright-test-token' };
const face = path.resolve('.e2e-fixtures/face.jpg');
const blank = path.resolve('.e2e-fixtures/blank.jpg');

test.beforeEach(async ({ page, request }) => {
  const status = await (await request.get('/api/status', { headers })).json();
  for (const participant of status.participants) await request.delete(`/api/participants/${participant}`, { headers });
  await request.post('/api/reset', { headers });
  await page.goto('/#token=playwright-test-token');
  await expect(page.locator('#connection-label')).toHaveText('Local engine connected');
});

test('desktop workspace, progressive assistance and accessible command navigation', async ({ page }) => {
  await expect(page.getByRole('heading', { name: 'Your recognition workspace.' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Enroll participant', exact: true })).toBeDisabled();
  await expect(page.locator('#metric-participants')).toHaveText('0');
  await page.screenshot({ path: 'test-results/workspace-desktop.png', fullPage: true });
  await page.keyboard.press('Control+k');
  await expect(page.locator('#command-dialog')).toBeVisible();
  await page.getByLabel('Search quick actions').fill('gallery');
  await page.getByRole('button', { name: 'Open participant gallery Navigate' }).click();
  await expect(page.getByRole('heading', { name: 'People, with permission.' })).toBeVisible();
  await page.getByRole('button', { name: 'Add participant', exact: true }).click();
  await expect(page.locator('#view-workspace')).toBeVisible();
});

test('real-model image enrollment, reference comparison, review, export and deletion', async ({ page }) => {
  const errors = []; page.on('pageerror', error => errors.push(error.message));
  await page.locator('#image-input').setInputFiles(face);
  await expect(page.getByRole('button', { name: 'Enroll participant', exact: true })).toBeEnabled();
  await expect(page.locator('#observation-count')).toHaveText('1 / 1');
  await page.getByRole('button', { name: 'Enroll participant', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Save participant', exact: true })).toBeDisabled();
  await page.getByLabel('Research ID', { exact: true }).fill('P001');
  await page.locator('#consent').check();
  await page.getByRole('button', { name: 'Save participant', exact: true }).click();
  await expect(page.locator('#enroll-dialog')).not.toBeVisible();
  await expect(page.locator('#metric-participants')).toHaveText('1');
  // Reusing a public engineering fixture validates wiring only, never recognition accuracy.
  await page.locator('#image-input').setInputFiles(face);
  await expect(page.locator('.review-card')).toHaveCount(1);
  await expect(page.locator('.review-card img')).toHaveCount(2);
  await page.screenshot({ path: 'test-results/workspace-review.png', fullPage: true });
  await page.getByRole('button', { name: 'Confirm demo alert', exact: true }).click();
  await expect(page.locator('.review-card')).toHaveCount(0);
  await page.getByRole('button', { name: 'Activity', exact: true }).click();
  await expect(page.locator('#activity-confirmed')).not.toHaveText('0');
  await expect(page.getByText('Demonstrative alert confirmed', { exact: true })).toBeVisible();
  const downloadPromise = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Export session', exact: true }).click();
  const download = await downloadPromise;
  const data = JSON.parse(await fs.readFile(await download.path(), 'utf8'));
  expect(data.version).toBe('0.2.0');
  expect(data.summary.confirmed).toBeGreaterThan(0);
  expect(data).not.toHaveProperty('participants');
  await page.getByRole('button', { name: /^Participants/ }).click();
  await page.getByLabel('Search participants').fill('P001');
  await expect(page.locator('.participant-card')).toHaveCount(1);
  await page.getByRole('button', { name: 'Delete P001', exact: true }).click();
  await page.getByRole('button', { name: 'Keep participant', exact: true }).click();
  await expect(page.locator('.participant-card')).toHaveCount(1);
  await page.getByRole('button', { name: 'Delete P001', exact: true }).click();
  await page.getByRole('button', { name: 'Delete participant', exact: true }).click();
  await expect(page.locator('.participant-card')).toHaveCount(0);
  expect(errors).toEqual([]);
});

test('no-face image gives a useful empty result without enrollment or alert', async ({ page }) => {
  await page.locator('#image-input').setInputFiles(blank);
  await expect(page.locator('#assistant-title')).toHaveText('No face detected yet');
  await expect(page.getByRole('button', { name: 'Enroll participant', exact: true })).toBeDisabled();
  await expect(page.locator('#review-count')).toHaveText('0');
  await page.getByRole('button', { name: 'Clear capture and pending evidence', exact: true }).click();
  await expect(page.locator('#stage-empty')).toBeVisible();
});

test('synthetic camera capture starts, analyzes and stops without a physical webcam', async ({ page }) => {
  await page.locator('#capture-primary').click();
  await expect(page.locator('#capture-badge')).toHaveText('Camera live');
  await expect(page.locator('#metric-frames')).not.toHaveText('0');
  await page.getByRole('button', { name: 'Stop', exact: true }).click();
  await expect(page.locator('#capture-badge')).toHaveText('No camera active');
  await expect(page.locator('#stage-empty')).toBeVisible();
});

test('camera permission failure gives an image-testing recovery path', async ({ page }) => {
  await page.addInitScript(() => {
    navigator.mediaDevices.getUserMedia = async () => { throw new DOMException('Permission denied in test', 'NotAllowedError'); };
  });
  await page.reload();
  await expect(page.locator('#connection-label')).toHaveText('Local engine connected');
  await page.locator('#capture-primary').click();
  await expect(page.locator('#banner')).toContainText('Camera permission was blocked');
  await page.getByRole('tab', { name: 'Test an image', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Choose image', exact: true }).last()).toBeEnabled();
});

test('tab-scoped key reconnects after reload and settings report actual runtime', async ({ page }) => {
  await page.reload();
  await expect(page.locator('#connection-label')).toHaveText('Local engine connected');
  await expect(page.locator('#connect-dialog')).not.toBeVisible();
  await page.getByRole('button', { name: 'Engine & settings', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Know what’s behind the decision.' })).toBeVisible();
  await expect(page.locator('#engine-details')).toContainText('OpenCV CPU');
  await expect(page.locator('#policy-details')).toContainText('0.45');
});

test('mobile workspace and image view have no horizontal overflow', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.getByRole('heading', { name: 'Your recognition workspace.' })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.screenshot({ path: 'test-results/workspace-mobile.png', fullPage: true });
  await page.locator('#image-input').setInputFiles(blank);
  await expect(page.locator('#assistant-title')).toHaveText('No face detected yet');
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
});
