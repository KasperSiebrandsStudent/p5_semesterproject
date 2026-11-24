const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
const read = (name) => fs.readFileSync(path.join(__dirname, '../ui/static/', name), 'utf8');
const config = { languages: { da: 'Danish', en: 'English', de: 'German' }, country_languages: { DK: ['da'], DE: ['de'], CH: ['de'] } };
function page({ saved = '', browser = ['en-GB'], fail = false, settings = config } = {}) {
  const storage = new Map(saved ? [['echo-reply-language', saved]] : []);
  const select = { value: 'auto', options: [{ textContent: '' }], disabled: true, add(option) { this.options.push(option); }, addEventListener(_, fn) { this.change = fn; } };
  const note = { textContent: '' }, preferences = { textContent: '' };
  const text = { textContent: '', dataset: { i18n: 'Overall results' } };
  const placeholder = { attrs: { 'data-i18n-placeholder': 'Ask for a programme…' }, getAttribute(k) { return this.attrs[k]; }, setAttribute(k,v) { this.attrs[k] = v; } };
  const document = { documentElement: { lang: 'en' }, getElementById: id => id === 'reply-language' ? select : id === 'preferences-note' ? preferences : note,
    querySelectorAll: selector => selector === '[data-i18n]' ? [text] : selector === '[data-i18n-placeholder]' ? [placeholder] : [] };
  const events = [];
  const window = { dispatchEvent: (event) => events.push(event.type) };
  const context = vm.createContext({ window, document, navigator: { languages: browser }, Intl, Event,
    Option: function(text, value) { this.text = text; this.value = value; },
    localStorage: { getItem: k => storage.get(k) || null, setItem: (k,v) => storage.set(k,v), removeItem: k => storage.delete(k) },
    fetch: async () => { if (fail) throw new Error('offline'); return { ok: true, json: async () => settings }; },
  });
  vm.runInContext(read('i18n.js'), context);
  vm.runInContext(read('language.js'), context);
  return { api: window.replyLanguage, ui: window.uiText, select, note, preferences, storage, document, text, placeholder, events };
}
test('Danish IP wins over an English browser and translates the UI', async () => {
  const p = page(); p.api.setCountry('DK'); await p.api.ready;
  assert.equal(p.api.value(), 'da'); assert.equal(p.select.value, 'auto'); assert.match(p.note.textContent, /Danmark/);
  assert.equal(p.document.documentElement.lang, 'da'); assert.equal(p.text.textContent, 'Samlede resultater');
  assert.equal(p.placeholder.attrs.placeholder, 'Spørg efter et program…');
});
test('manual choice survives late geolocation, is persisted, and controls menus and replies', async () => {
  const p = page({ saved: 'en' }); await p.api.ready; p.api.setCountry('DE');
  assert.equal(p.api.value(), 'en'); assert.match(p.note.textContent, /saved/);
  p.select.value = 'da'; p.select.change(); p.api.setCountry('DE');
  assert.equal(p.api.value(), 'da'); assert.equal(p.document.documentElement.lang, 'da');
  assert.equal(p.storage.get('echo-reply-language'), 'da');
  const reload = page({ saved: p.storage.get('echo-reply-language') }); await reload.api.ready;
  assert.equal(reload.api.value(), 'da');
});
test('returning to automatic removes the override and updates the UI', async () => {
  const p = page({ saved: 'en' }); p.api.setCountry('DK'); await p.api.ready;
  p.select.value = 'auto'; p.select.change();
  assert.equal(p.api.value(), 'da'); assert.equal(p.storage.has('echo-reply-language'), false);
  assert.equal(p.text.textContent, 'Samlede resultater');
});
test('German IP wins over a Danish browser', async () => {
  const p = page({ browser: ['da-DK'] }); await p.api.ready; p.api.setCountry('DE');
  assert.equal(p.api.value(), 'de'); assert.equal(p.text.textContent, 'Gesamtergebnisse');
});
test('failed lookup falls back to supported browser language and localizes the hint', async () => {
  const p = page({ browser: ['de-DE'] }); p.api.setCountry(null); await p.api.ready;
  assert.equal(p.api.value(), 'de'); assert.match(p.preferences.textContent, /IP-Abfrage nicht verfügbar/);
});
test('unsupported country uses the first supported browser preference', async () => {
  const p = page({ browser: ['es-ES', 'de-DE', 'en'] }); p.api.setCountry('ES'); await p.api.ready;
  assert.equal(p.api.value(), 'de');
});
test('unsupported country and browser fall back to English', async () => {
  const p = page({ browser: ['ja-JP'] }); p.api.setCountry('JP'); await p.api.ready;
  assert.equal(p.api.value(), 'en'); assert.equal(p.text.textContent, 'Overall results');
});
test('old saved languages are ignored and the menu contains exactly the three requested languages', async () => {
  const p = page({ saved: 'ca', browser: ['da-DK'], settings: { ...config, languages: { ...config.languages, ca: 'Catalan' } } });
  p.api.setCountry(null); await p.api.ready;
  assert.equal(p.api.value(), 'da'); assert.equal(p.select.value, 'auto');
  assert.deepEqual(p.select.options.slice(1).map(o => o.value), ['da', 'en', 'de']);
});
test('failed settings do not prevent built-in IP and browser defaults', async () => {
  const p = page({ fail: true }); p.api.setCountry('DK'); await p.api.ready;
  assert.equal(p.api.value(), 'da'); assert.equal(p.select.disabled, false);
});
test('language changes notify renderers, without notifications for unchanged language', async () => {
  const p = page(); await p.api.ready;
  p.api.setCountry('DE'); p.api.setCountry('DE');
  assert.deepEqual(p.events, ['echo-language-change']);
});
test('UI placeholders preserve original values and translated markup is trusted copy only', async () => {
  const p = page({ saved: 'de' }); await p.api.ready;
  assert.equal(p.ui.t('Season {0}', 2), 'Staffel 2');
  assert.equal(p.ui.t('Unknown technical label'), 'Unknown technical label');
});
