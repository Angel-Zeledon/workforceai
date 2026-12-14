// Offline page behaviour (a file, not inline: the CSP only allows same-origin scripts).
(function () {
  var lang = 'en';
  try {
    var saved = localStorage.getItem('pycaret-lang');
    lang = saved === 'es' || saved === 'en' ? saved : (navigator.language || 'en').slice(0, 2) === 'es' ? 'es' : 'en';
  } catch (e) {
    /* storage unavailable: English */
  }
  document.documentElement.lang = lang;
  document.querySelectorAll('[data-lang]').forEach(function (el) {
    el.hidden = el.getAttribute('data-lang') !== lang;
  });
  document.querySelectorAll('[data-retry]').forEach(function (b) {
    b.addEventListener('click', function () {
      location.reload();
    });
  });
  window.addEventListener('online', function () {
    location.reload();
  });
})();
