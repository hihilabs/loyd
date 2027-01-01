// Colours for the Loyd window. Runs before the page draws, so a light theme never flashes dark.
// You keep one dark and one light theme; "Match" shows whichever your phone or computer is set to.
// Kept on this device only: the phone and the computer can look different.
(() => {
  const THEMES = [
    { id: 'hihi', name: 'Hi Hi night', about: 'Pink and purple', dark: true },
    { id: 'teal', name: 'Teal and black', about: 'Teal on black', dark: true },
    { id: 'lilac', name: 'Lilac day', about: 'Pink and purple, light', dark: false },
    { id: 'seaglass', name: 'Sea glass', about: 'Teal on white', dark: false },
    { id: 'paper', name: 'Paper', about: 'Plum and ink on cream', dark: false },
  ];
  const KEY = 'hihi-look', DEFAULT = { mode: 'dark', dark: 'hihi', light: 'lilac' };
  const night = matchMedia('(prefers-color-scheme: dark)');
  const known = (id, dark) => THEMES.some(t => t.id === id && t.dark === dark);

  function get() {
    let v = {};
    try { v = JSON.parse(localStorage.getItem(KEY)) || {}; } catch (_) { /* nothing kept, or storage off */ }
    return {
      mode: ['dark', 'light', 'match'].includes(v.mode) ? v.mode : DEFAULT.mode,
      dark: known(v.dark, true) ? v.dark : DEFAULT.dark,
      light: known(v.light, false) ? v.light : DEFAULT.light,
    };
  }
  function shown(v = get()) {
    const dark = v.mode === 'match' ? night.matches : v.mode === 'dark';
    return dark ? v.dark : v.light;
  }
  function apply() {
    const root = document.documentElement;
    root.dataset.theme = shown();
    // The phone's bar above the page takes the page's own background.
    const bg = getComputedStyle(root).getPropertyValue('--bg').trim();
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta && bg) meta.content = bg;
    // In the Loyd app, its own screens (locked boards, rooms) take the same theme.
    try { if (window.MyHiHiLook) window.MyHiHiLook.set(JSON.stringify(get())); } catch (_) { /* an older app */ }
  }
  function set(change) {
    const v = { ...get(), ...change };
    try { localStorage.setItem(KEY, JSON.stringify(v)); } catch (_) { /* still applies for now */ }
    apply();
    return v;
  }
  night.addEventListener('change', () => { if (get().mode === 'match') apply(); });
  window.hihiTheme = { THEMES, get, set, shown };
  apply();
})();
