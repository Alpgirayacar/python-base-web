// The admin panel's narrow-screen menu (spec 0001 CB-7). A file, not inline: the CSP forbids
// inline scripts. Loaded in <head> without defer, so the "js" class is on <html> before the page
// paints and the menu does not flash open; without JavaScript the menu simply stays open.
(function () {
  'use strict';
  document.documentElement.classList.add('js');

  function setUp() {
    var toggle = document.querySelector('.menu-toggle');
    var menu = toggle && document.getElementById(toggle.getAttribute('aria-controls'));
    if (!menu) {
      return;
    }

    function setOpen(open) {
      menu.classList.toggle('is-open', open);
      toggle.setAttribute('aria-expanded', open ? 'true' : 'false');
      toggle.setAttribute(
        'aria-label',
        open ? toggle.getAttribute('data-label-close') : toggle.getAttribute('data-label-open')
      );
    }

    toggle.addEventListener('click', function () {
      setOpen(toggle.getAttribute('aria-expanded') !== 'true');
    });

    // Escape closes the open menu and returns focus to the button.
    menu.addEventListener('keydown', function (event) {
      if (event.key === 'Escape') {
        setOpen(false);
        toggle.focus();
      }
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', setUp);
  } else {
    setUp();
  }
})();
