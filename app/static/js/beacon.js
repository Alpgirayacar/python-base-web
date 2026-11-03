// Click counting: an element with data-track="<name>" sends its name to /e when clicked.
// The server counts only names on its allow-list (app/web/tracking.py, CLICK_NAMES); nothing
// identifies the visitor. Page views are counted on the server, not here.
(function () {
  'use strict';
  if (!navigator.sendBeacon) {
    return;
  }
  document.addEventListener('click', function (event) {
    var target = event.target.closest ? event.target.closest('[data-track]') : null;
    if (target) {
      navigator.sendBeacon('/e', new URLSearchParams({ n: target.getAttribute('data-track') }));
    }
  }, { capture: true, passive: true });
  document.addEventListener('play', function (event) {
    var target = event.target;
    if (target && target.getAttribute && target.getAttribute('data-track')) {
      navigator.sendBeacon('/e', new URLSearchParams({ n: target.getAttribute('data-track') }));
    }
  }, true);
})();
