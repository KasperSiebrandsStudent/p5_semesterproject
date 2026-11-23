// Reply language is a presentation preference, independent of playback country.
(() => {
  const select = document.getElementById('reply-language');
  const note = document.getElementById('language-note');
  const preferencesNote = document.getElementById('preferences-note');
  let languages = { en: 'English' }, countryLanguages = {}, ipCountry = null, lookupFinished = false;
  let automatic = 'en';
  let saved = '';
  try { saved = localStorage.getItem('echo-reply-language') || ''; } catch (_) {}
  const browserLanguages = () => (navigator.languages || [navigator.language]).map((value) => {
    const code = String(value || '').toLowerCase().split('-')[0];
    return ['nb', 'nn'].includes(code) ? 'no' : code;
  });
  function update() {
    const candidates = countryLanguages[ipCountry] || [];
    const browser = browserLanguages();
    automatic = candidates.length
      ? browser.find((code) => candidates.includes(code)) || candidates[0]
      : browser.find((code) => languages[code]) || 'en';
    preferencesNote.textContent = !lookupFinished ? 'Finding defaults from your IP country…'
      : !ipCountry ? 'IP lookup unavailable. Check both selections.'
      : !candidates.length ? 'The reply default uses your browser. Change either choice.'
      : 'Defaults use your IP country. Change either choice.';
    select.options[0].textContent = `Automatic (${languages[automatic]})`;
    if (select.value !== 'auto') {
      note.textContent = `Replies in ${languages[select.value]}. Your choice is saved in this browser.`;
    } else if (!lookupFinished) {
      note.textContent = 'Detecting reply language from your IP country…';
    } else if (candidates.length) {
      const name = new Intl.DisplayNames(['en'], { type: 'region' }).of(ipCountry);
      note.textContent = `${languages[automatic]} suggested for IP country ${name}. VPNs can affect this. You can choose another language.`;
    } else {
      note.textContent = `Using ${languages[automatic]} from browser preferences or the English fallback; no supported IP-country default is available.`;
    }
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
      languages = data.languages;
      countryLanguages = data.country_languages;
    } catch (_) { /* English remains usable when settings cannot be loaded. */ }
    for (const [code, name] of Object.entries(languages).sort((a, b) => a[1].localeCompare(b[1]))) {
      select.add(new Option(name, code));
    }
    select.value = languages[saved] ? saved : 'auto';
    select.disabled = false;
    update();
  })();
  window.replyLanguage = {
    ready,
    value: () => select.value === 'auto' ? automatic : select.value,
    setCountry: (code) => { ipCountry = code; lookupFinished = true; update(); },
  };
})();
