const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(path.resolve(__dirname, '../../src/frontend/js/bilibili-publish-panel.js'), 'utf8');
class FakeFormData {
  constructor(form) { this.values = form.values; }
  get(key) { return this.values[key] ?? null; }
}
const context = { FormData: FakeFormData, Date, Set, Map, console, window: {} };
vm.runInNewContext(`${source}\nthis.Panel = BilibiliPublishPanel;`, context);

function assertDefaultWindow(startValue, endValue, publishValue) {
  const publishDate = new Date(publishValue);
  const expectedStart = new Date(publishDate);
  expectedStart.setDate(expectedStart.getDate() + 2);
  const expectedEnd = new Date(publishDate);
  expectedEnd.setFullYear(expectedEnd.getFullYear() + 1);
  const format = (date) => `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}T${String(date.getHours()).padStart(2, '0')}:${String(date.getMinutes()).padStart(2, '0')}`;
  assert.equal(startValue, format(expectedStart));
  assert.equal(endValue, format(expectedEnd));
}

function testSharedPanelDefaults() {
  const fields = {
    'schedule-enabled': { checked: true },
    'schedule-time': { value: '2026-12-03T09:57' },
    'limited-free-start': { value: '' },
    'limited-free-end': { value: '' },
  };
  const panel = Object.create(context.Panel.prototype);
  panel.field = (name) => fields[name] || null;
  panel.setLimitedFreeDefaultWindow();
  assertDefaultWindow(fields['limited-free-start'].value, fields['limited-free-end'].value, fields['schedule-time'].value);
}

function testPublisherDefaults() {
  const publisherSource = fs.readFileSync(path.resolve(__dirname, '../../src/frontend/js/publisher/main.js'), 'utf8');
  const fields = {
    bili_schedule_enabled: { checked: true },
    bili_schedule_time: { value: '2026-12-03T09:57' },
    bili_charging_pay: { checked: true },
    bili_limited_free_enabled: { checked: true, disabled: false },
    bili_limited_free_start: { value: '', disabled: true },
    bili_limited_free_end: { value: '', disabled: true },
  };
  const publisherContext = {
    Date, Number, console, Image: class Image {}, window: {},
    document: { getElementById: (id) => fields[id] || null, addEventListener: () => {} },
  };
  vm.runInNewContext(publisherSource, publisherContext);
  publisherContext.setBiliLimitedFreeDefaultWindow();
  assertDefaultWindow(fields.bili_limited_free_start.value, fields.bili_limited_free_end.value, fields.bili_schedule_time.value);
  publisherContext.refreshBiliLimitedFreeInputs();
  assert.equal(fields.bili_limited_free_start.disabled, false);
  assert.equal(fields.bili_limited_free_end.disabled, false);
  assert.equal(publisherContext.getBiliLimitedFreeWindow().enabled, true);
}

async function submitWindow({ checked, start, end }) {
  const fields = {
    submit: { innerHTML: '投递', disabled: false },
    'schedule-enabled': { checked: false },
    'upower-level': { value: 'level-1', selectedOptions: [{ dataset: { price: '30' } }] },
    'limited-free-enabled': { checked },
    'limited-free-start': { value: start },
    'limited-free-end': { value: end },
  };
  const panel = Object.create(context.Panel.prototype);
  panel.options = { defaultTags: '财经', defaultTid: 207, uploadPath: () => '/upload' };
  panel.job = { job_id: 'job-1' };
  panel.chargingOptionsByCredential = { 'account-1': { levels: [{ id: 'level-1' }] } };
  panel.chargingOptionsErrorByCredential = {};
  panel.field = (name) => fields[name] || null;
  panel.videoOptions = () => [{ key: 'landscape', defaultTitle: '视频' }];
  panel.loadChargingOptions = async () => {};
  panel.uploads = () => [];
  panel.readFormDraft = () => ({});
  panel.refreshHistory = () => {};
  const notices = [];
  panel.notify = (message) => notices.push(message);
  let body = null;
  panel.request = async (_path, options) => {
    body = JSON.parse(options.body);
    return { data: { upload_task: { task_id: 'task-1' } } };
  };
  const form = {
    values: { credential_id: 'account-1', video_key: 'landscape', charging_enabled: '1' },
    querySelector(selector) {
      return selector.includes('charging_preview_end_time') ? { value: '00:03:00' } : { checked: true };
    },
  };
  await panel.submit(form);
  return { body, notices };
}

(async () => {
  testSharedPanelDefaults();
  testPublisherDefaults();
  const start = '2026-12-03T09:52';
  const end = '2026-12-08T09:52';
  const enabled = await submitWindow({ checked: true, start, end });
  assert.equal(enabled.body.charging_pay.limited_free.enabled, true);
  assert.equal(enabled.body.charging_pay.limited_free.start_time, Math.floor(new Date(start).getTime() / 1000));
  assert.equal(enabled.body.charging_pay.limited_free.end_time, Math.floor(new Date(end).getTime() / 1000));

  const disabled = await submitWindow({ checked: false, start, end });
  assert.equal('limited_free' in disabled.body.charging_pay, false);

  const invalid = await submitWindow({ checked: true, start: end, end: start });
  assert.equal(invalid.body, null);
  assert.match(invalid.notices[0], /限时免费结束时间/);
  console.log('Bilibili limited free contract: ok');
})().catch((error) => { console.error(error); process.exitCode = 1; });
