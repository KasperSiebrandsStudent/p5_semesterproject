// One presentation language for menus and replies, independent of playback country.
(() => {
  const select = document.getElementById('reply-language');
  const note = document.getElementById('language-note');
  const preferencesNote = document.getElementById('preferences-note');
  const names = { da: 'Dansk', en: 'English', de: 'Deutsch' };
  const t = (...args) => window.uiText.t(...args);
  // Built-in defaults also work when the settings endpoint cannot be reached.
  let countryLanguages = { DK: ['da'], AT: ['de'], CH: ['de'], DE: ['de'], LI: ['de'],
    AU: ['en'], CA: ['en'], GB: ['en'], IE: ['en'], NZ: ['en'], US: ['en'] };
  let ipCountry = null, lookupFinished = false, automatic = 'en';
  let saved = '';
  try { saved = localStorage.getItem('echo-reply-language') || ''; } catch (_) {}
  const browserLanguages = () => (navigator.languages?.length ? navigator.languages : [navigator.language])
    .map((value) => String(value || '').toLowerCase().split('-')[0]);
  function update() {
    const candidates = (countryLanguages[ipCountry] || []).filter((code) => names[code]);
    const browser = browserLanguages();
    automatic = candidates.length
      ? browser.find((code) => candidates.includes(code)) || candidates[0]
      : browser.find((code) => names[code]) || 'en';
    const language = select.value === 'auto' ? automatic : select.value;
    const changed = document.documentElement.lang !== language;
    document.documentElement.lang = language;
    window.uiText.apply();
    preferencesNote.textContent = !lookupFinished ? t('Finding defaults from your IP country…')
      : !ipCountry ? t('IP lookup unavailable. Check both selections.')
      : !candidates.length ? t('The default uses your browser. Change either choice.')
      : t('Defaults use your IP country. Change either choice.');
    select.options[0].textContent = t('Automatic ({0})', names[automatic]);
    if (select.value !== 'auto') {
      note.textContent = t('UI and replies use {0}. Your choice is saved in this browser.', names[language]);
    } else if (!lookupFinished) {
      note.textContent = t('Detecting language from your IP country…');
    } else if (candidates.length) {
      const name = new Intl.DisplayNames([language], { type: 'region' }).of(ipCountry);
      note.textContent = t('{0} suggested for IP country {1}. VPNs can affect this. You can choose another language.', names[automatic], name);
    } else {
      note.textContent = t('Using {0} from browser preferences or the English fallback; no supported IP-country default is available.', names[automatic]);
    }
    if (changed) window.dispatchEvent(new Event('echo-language-change'));
  }
  select.addEventListener('change', () => {
    try {
      if (select.value === 'auto') localStorage.removeItem('echo-reply-language');
      else localStorage.setItem('echo-reply-language', select.value);
    } catch (_) {}
    update();
  });
  const ready = (async () => {
    try {
      const response = await fetch('/api/response-languages');
      if (!response.ok) throw new Error('Language settings unavailable');
      const data = await response.json();
      countryLanguages = data.country_languages || countryLanguages;
    } catch (_) { /* Built-in country/browser defaults remain usable offline. */ }
    for (const [code, name] of Object.entries(names)) select.add(new Option(name, code));
    select.value = names[saved] ? saved : 'auto';
    select.disabled = false;
    update();
  })();
  window.replyLanguage = {
    ready,
    value: () => select.value === 'auto' ? automatic : select.value,
    setCountry: (code) => { ipCountry = code; lookupFinished = true; update(); },
  };
})();
