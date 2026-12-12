const { test, expect } = require('@playwright/test');
const path = require('node:path');
const fs = require('node:fs/promises');
const headers = { 'X-Research-Token': 'playwright-test-token' };
const face = path.resolve('.e2e-fixtures/face.jpg');
const blank = path.resolve('.e2e-fixtures/blank.jpg');

test.beforeEach(async ({ page, request }) => {
  await request.post('/api/experiments/stop', { headers });
  const diagnostics = await (await request.get('/api/diagnostics', { headers })).json();
  for (const item of diagnostics.sessions) await request.delete(`/api/experiments/${item.id}`, { headers });
  const status = await (await request.get('/api/status', { headers })).json();
  for (const participant of status.participants) await request.delete(`/api/participants/${participant}`, { headers });
  await request.post('/api/reset', { headers });
  await page.goto('/#token=playwright-test-token');
  await expect(page.locator('#connection-label')).toHaveText('Local engine connected');
});

test('multiview enrollment and recorded tests retain no-face and candidate captures', async ({ page }) => {
  const errors = []; page.on('pageerror', error => errors.push(error.message));
  await page.locator('#image-input').setInputFiles(face);
  await page.locator('#enroll-open').click();
  await page.locator('#consent').check();
  await page.locator('#enroll-submit').click();
  await expect(page.locator('#enroll-dialog')).not.toBeVisible();
  await page.locator('#image-input').setInputFiles(face);
  await page.locator('#enroll-add-view').click();
  await expect(page.locator('#enroll-mode')).toHaveValue('add_view');
  await page.locator('#enroll-view-label').selectOption('left');
  await page.locator('#consent').check();
  await page.locator('#enroll-submit').click();
  await expect(page.locator('#enroll-dialog')).not.toBeVisible();
  await page.locator('#test-start-open').click();
  await page.getByLabel('Test label', { exact: true }).fill('Engineering capture evidence');
  await page.locator('#test-participants').fill('P001');
  await page.locator('#test-camera-label').fill('Browser fixture');
  await expect(page.locator('#test-start-confirm')).toBeDisabled();
  await page.locator('#test-consent').check();
  await page.locator('#test-start-confirm').click();
  await expect(page.locator('#test-start-dialog')).not.toBeVisible();
  await expect(page.locator('#test-status')).toContainText('Recording');
  await page.locator('#image-input').setInputFiles(blank);
  await expect(page.locator('#assistant-title')).toHaveText('No face detected yet');
  await page.locator('#image-input').setInputFiles(face);
  await expect(page.locator('#reviews .review-card')).toHaveCount(1);
  await page.locator('#test-stop').click();
  await expect(page.locator('#test-status')).toContainText('not recording');
  await page.getByRole('button', { name: /^Diagnostics & tests/ }).click();
  await expect(page.locator('#logs-health')).toHaveText('Application logging is healthy');
  await page.getByRole('button', { name: 'View captures', exact: true }).click();
  await expect(page.locator('#test-frames .test-frame-card')).toHaveCount(2);
  await expect(page.locator('#test-frames')).toContainText('no_face');
  await expect(page.locator('#test-frames')).toContainText('candidate');
  await page.getByRole('button', { name: 'View original & annotated', exact: true }).first().click();
  await expect(page.locator('#test-frame-dialog img')).toHaveCount(2);
  await expect(page.locator('#test-frame-dialog img').first()).toBeVisible();
  await page.getByRole('button', { name: 'Close recorded frame', exact: true }).click();
  await page.locator('#test-verify').click();
  await expect(page.locator('#test-verification')).toContainText('Verified 2 observations');
  const downloaded = page.waitForEvent('download');
  await page.locator('#test-download').click();
  const download = await downloaded;
  expect(download.suggestedFilename()).toMatch(/\.zip$/);
  const bytes = await fs.readFile(await download.path());
  expect(bytes.subarray(0,2).toString()).toBe('PK');
  expect(bytes.includes(Buffer.from('SHA256SUMS.txt'))).toBe(true);
  await page.screenshot({ path: 'test-results/diagnostics-evidence.png', fullPage: true });
  await page.reload();
  await page.getByRole('button', { name: /^Diagnostics & tests/ }).click();
  await expect(page.locator('#test-sessions')).toContainText('Engineering capture evidence');
  await page.getByRole('button', { name: 'View captures', exact: true }).click();
  await page.locator('#test-delete-open').click();
  await page.locator('#test-delete-confirm').click();
  await expect(page.locator('#test-sessions')).toContainText('No recorded tests yet');
  expect(errors).toEqual([]);
});

test('diagnostics and test setup fit mobile screens', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole('button', { name: /^Diagnostics & tests/ }).click();
  await expect(page.getByRole('heading', { name: 'Every observation, traceable.' })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.screenshot({ path:'test-results/diagnostics-mobile.png',fullPage:true });
  await page.locator('#diagnostics-start').click();
  await expect(page.locator('#test-start-dialog')).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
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
  await expect(page.locator('#reviews .review-card')).toHaveCount(1);
  await expect(page.locator('#reviews .review-card img')).toHaveCount(2);
  await page.screenshot({ path: 'test-results/workspace-review.png', fullPage: true });
  await page.getByRole('button', { name: 'Confirm demo alert', exact: true }).click();
  await expect(page.locator('#reviews .review-card')).toHaveCount(0);
  await page.getByRole('button', { name: 'Activity', exact: true }).click();
  await expect(page.locator('#activity-confirmed')).not.toHaveText('0');
  await expect(page.getByText('Demonstrative alert confirmed', { exact: true })).toBeVisible();
  const downloadPromise = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Export session', exact: true }).click();
  const download = await downloadPromise;
  const data = JSON.parse(await fs.readFile(await download.path(), 'utf8'));
  expect(data.version).toBe('0.4.0');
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

test('reviews navigation shares the queue and exports retained evidence with embedded images', async ({ page, request }) => {
  await page.getByRole('button', { name: /^Reviews & reports/ }).click();
  await page.getByLabel('Save new candidate evidence', { exact: true }).check();
  await expect(page.locator('#report-capacity')).toContainText('Capture on');
  await page.getByRole('button', { name: 'Workspace', exact: true }).click();
  await page.locator('#image-input').setInputFiles(face);
  await page.getByRole('button', { name: 'Enroll participant', exact: true }).click();
  await page.getByLabel('Research ID', { exact: true }).fill('P001');
  await page.locator('#consent').check();
  await page.getByRole('button', { name: 'Save participant', exact: true }).click();
  await expect(page.locator('#enroll-dialog')).not.toBeVisible();
  await page.locator('#image-input').setInputFiles(face);
  await expect(page.locator('#reviews .review-card')).toHaveCount(1);
  await page.getByRole('button', { name: /^Reviews & reports/ }).click();
  await expect(page.locator('#reports-live-reviews .review-card')).toHaveCount(1);
  await expect(page.locator('#reports-live-reviews img')).toHaveCount(2);
  await page.getByRole('button', { name: 'Confirm demo alert', exact: true }).click();
  await expect(page.locator('#reports-live-reviews .review-card')).toHaveCount(0);
  await page.getByRole('tab', { name: 'Evidence history', exact: true }).click();
  await expect(page.locator('#report-rows tr')).toHaveCount(1);
  await expect(page.locator('#report-rows')).toContainText('Confirmed');
  await page.getByRole('button', { name: 'Details & notes', exact: true }).click();
  await page.getByLabel('Reviewer label (optional)', { exact: true }).fill('Researcher 01');
  await page.getByLabel('Report notes', { exact: true }).fill('Controlled image fixture; functionality check only.');
  await page.getByRole('button', { name: 'Save evidence and notes', exact: true }).click();
  await expect(page.locator('#report-detail-dialog')).not.toBeVisible();
  await page.getByLabel('Review outcome', { exact: true }).selectOption('confirmed');
  await expect(page.locator('#report-result-count')).toContainText('1 matching record');
  await page.locator('#report-select-page').check();
  await expect(page.locator('#report-selected-count')).toHaveText('1 selected');
  await page.locator('#report-export-open').click();
  await page.getByLabel('Report title', { exact: true }).fill('Controlled recognition evidence');
  const downloadPromise = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Download Excel with images', exact: true }).click();
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toMatch(/\.xlsx$/);
  const bytes = await fs.readFile(await download.path());
  expect(bytes.subarray(0, 2).toString()).toBe('PK');
  expect(bytes.length).toBeGreaterThan(10000);
  await page.screenshot({ path: 'test-results/reviews-and-reports.png', fullPage: true });
  await page.reload();
  await expect(page.locator('#connection-label')).toHaveText('Local engine connected');
  await page.getByRole('button', { name: /^Reviews & reports/ }).click();
  await page.getByRole('tab', { name: 'Evidence history', exact: true }).click();
  await expect(page.locator('#report-rows')).toContainText('Researcher 01');
  const id = await page.locator('#report-rows input[type="checkbox"]').getAttribute('aria-label');
  await page.getByRole('button', { name: `Delete ${id.replace('Select ', '')}`, exact: true }).click();
  await page.getByRole('button', { name: 'Delete evidence', exact: true }).click();
  await expect(page.locator('#report-rows')).toContainText('No matching evidence');
  await request.put('/api/reports/settings', { headers, data: { capture_enabled: false } });
});

test('reviews and reports controls remain within a mobile viewport', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole('button', { name: /^Reviews & reports/ }).click();
  await expect(page.getByRole('heading', { name: 'Reviews, with a record.' })).toBeVisible();
  await page.getByRole('tab', { name: 'Evidence history', exact: true }).click();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.screenshot({ path: 'test-results/reports-mobile.png', fullPage: true });
});

