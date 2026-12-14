// Apply the saved theme before first paint so dark mode does not flash light.
try {
  var t = JSON.parse(localStorage.getItem('pycaret-ui-prefs') || '{}').state;
  t = t && t.theme;
  if (t === 'dark' || (t === 'system' && matchMedia('(prefers-color-scheme: dark)').matches)) {
    document.documentElement.classList.add('dark');
  }
} catch {
  // storage unavailable: keep the default theme
}
