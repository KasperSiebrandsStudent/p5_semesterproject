const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname, '../ui/static/language.js'), 'utf8');
const config = { languages: { da: 'Danish', en: 'English', de: 'German', ca: 'Catalan', es: 'Spanish' }, country_languages: { DK: ['da'], DE: ['de'], ES: ['es', 'ca'] } };
function page({ saved = '', browser = ['en-GB'], fail = false } = {}) {
  const storage = new Map(saved ? [['echo-reply-language', saved]] : []);
  const select = { value: 'auto', options: [{ textContent: '' }], disabled: true, add(option) { this.options.push(option); }, addEventListener(_, fn) { this.change = fn; } };
  const note = { textContent: '' }, preferences = { textContent: '' };
  const window = {};
  vm.runInNewContext(source, { window, document: { getElementById: id => id === 'reply-language' ? select : id === 'preferences-note' ? preferences : note },
    navigator: { languages: browser }, Intl, Option: function(text, value) { this.text = text; this.value = value; },
    localStorage: { getItem: k => storage.get(k) || null, setItem: (k,v) => storage.set(k,v), removeItem: k => storage.delete(k) },
    fetch: async () => { if (fail) throw new Error('offline'); return { ok: true, json: async () => config }; },
  });
  return { api: window.replyLanguage, select, note, preferences, storage };
}
test('Danish IP wins over an English browser and remains automatic', async () => {
  const p = page(); p.api.setCountry('DK'); await p.api.ready;
  assert.equal(p.api.value(), 'da'); assert.equal(p.select.value, 'auto'); assert.match(p.note.textContent, /Denmark/);
});
test('manual selection survives late geolocation and reload', async () => {
  const p = page({ saved: 'en' }); await p.api.ready; p.api.setCountry('DE');
  assert.equal(p.api.value(), 'en'); assert.match(p.note.textContent, /saved/);
  p.select.value = 'da'; p.select.change(); p.api.setCountry('ES');
  assert.equal(p.api.value(), 'da'); assert.equal(p.storage.get('echo-reply-language'), 'da');
});
test('returning to automatic removes the override', async () => {
  const p = page({ saved: 'en' }); p.api.setCountry('DK'); await p.api.ready;
  p.select.value = 'auto'; p.select.change();
  assert.equal(p.api.value(), 'da'); assert.equal(p.storage.has('echo-reply-language'), false);
});
test('multilingual IP country uses a matching browser language', async () => {
  const p = page({ browser: ['ca-ES', 'en'] }); await p.api.ready; p.api.setCountry('ES');
  assert.equal(p.api.value(), 'ca');
});
test('failed lookup falls back to browser language and shows one shared warning', async () => {
  const p = page({ browser: ['de-DE'] }); p.api.setCountry(null); await p.api.ready;
  assert.equal(p.api.value(), 'de'); assert.match(p.preferences.textContent, /IP lookup unavailable/);
});
test('unsupported country and browser fall back to English', async () => {
  const p = page({ browser: ['ja-JP'] }); p.api.setCountry('JP'); await p.api.ready;
  assert.equal(p.api.value(), 'en');
});
test('invalid saved choice and failed settings leave a usable English fallback', async () => {
  const p = page({ saved: 'not-a-language', fail: true }); p.api.setCountry(null); await p.api.ready;
  assert.equal(p.api.value(), 'en'); assert.equal(p.select.disabled, false);
});
