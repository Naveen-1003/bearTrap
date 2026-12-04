/** Theme preference: 'system' (follow the OS), 'light' or 'dark'. Stored per browser; the inline script in index.html applies it before first paint. */
const KEY = 'bt-theme';
const MQ = '(prefers-color-scheme: dark)';

export function getPref() {
  try {
    const v = localStorage.getItem(KEY);
    return v === 'light' || v === 'dark' ? v : 'system';
  } catch {
    return 'system';
  }
}

export function resolve(pref) {
  if (pref === 'light' || pref === 'dark') return pref;
  return window.matchMedia && window.matchMedia(MQ).matches ? 'dark' : 'light';
}

export function applyPref(pref) {
  document.documentElement.dataset.theme = resolve(pref);
}

export function setPref(pref) {
  try {
    if (pref === 'system') localStorage.removeItem(KEY);
    else localStorage.setItem(KEY, pref);
  } catch {
    /* storage blocked: the choice still applies for this page view */
  }
  applyPref(pref);
}

/** Re-apply when the OS theme changes while the preference is 'system'. Returns an unsubscribe function. */
export function watchSystem() {
  if (!window.matchMedia) return () => {};
  const mq = window.matchMedia(MQ);
  const onChange = () => {
    if (getPref() === 'system') applyPref('system');
  };
  mq.addEventListener('change', onChange);
  return () => mq.removeEventListener('change', onChange);
}
