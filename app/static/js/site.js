// The public site's small behaviours (spec 0004). Everything works without JavaScript:
// the menu is open, the sort and filter forms have a submit button, the gallery shows every image.
(function () {
  'use strict';
  document.documentElement.classList.remove('no-js');

  // Narrow screens: the menu button opens and closes the main navigation.
  var toggle = document.querySelector('[data-menu-toggle]');
  var nav = document.getElementById('main-nav');
  if (toggle && nav) {
    toggle.addEventListener('click', function () {
      var open = nav.classList.toggle('is-open');
      toggle.setAttribute('aria-expanded', open ? 'true' : 'false');
      toggle.setAttribute('aria-label', open ? toggle.dataset.labelClose : toggle.dataset.labelOpen);
    });
  }

  // Sort and filter selects apply on change; their submit button is only needed without JS.
  document.querySelectorAll('[data-autosubmit]').forEach(function (form) {
    form.querySelectorAll('select').forEach(function (select) {
      select.addEventListener('change', function () { form.submit(); });
    });
    form.querySelectorAll('[data-autosubmit-button]').forEach(function (button) {
      button.classList.add('visually-hidden');
    });
  });

  // Product gallery: a thumbnail shows its image in the main frame.
  var main = document.querySelector('[data-gallery-main]');
  if (main) {
    document.querySelectorAll('[data-gallery-thumb]').forEach(function (button) {
      button.addEventListener('click', function () {
        main.src = button.dataset.src;
        main.alt = button.dataset.alt || '';
        document.querySelectorAll('[data-gallery-thumb]').forEach(function (other) {
          other.setAttribute('aria-pressed', other === button ? 'true' : 'false');
        });
      });
    });
  }
})();
