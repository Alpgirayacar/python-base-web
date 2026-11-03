// The article editor (templates/admin/articles/form.html): format buttons over a plain textarea,
// and "import from a document" (DOCX/PDF -> {title, html} from /admin/articles/import).
//
// The textarea holds HTML; the buttons write tags around the selection. The server cleans the
// body with its allow-list on save (HtmlSanitizer), so nothing here is a security boundary.
// User-facing texts come from data-msg-* attributes of the template (Turkish lives there only).
(function () {
  'use strict';

  var MAX_BYTES = 20 * 1024 * 1024;

  function oneLine(text) {
    return text.replace(/\s+/g, ' ').trim();
  }

  function paragraphs(text) {
    return text.replace(/\r\n?/g, '\n').split(/\n[ \t]*\n/).map(function (chunk) {
      var trimmed = chunk.trim();
      if (trimmed === '' || /^<(p|h[1-6]|ul|ol|li|blockquote|table|figure|hr)\b/i.test(trimmed)) {
        return trimmed;
      }
      return '<p>' + trimmed.replace(/\n/g, '<br>\n') + '</p>';
    }).filter(function (chunk) { return chunk !== ''; }).join('\n\n');
  }

  var makers = {
    p: function (text) { return paragraphs(text) || '<p>…</p>'; },
    h2: function (text) { return '<h2>' + (oneLine(text) || '…') + '</h2>'; },
    h3: function (text) { return '<h3>' + (oneLine(text) || '…') + '</h3>'; },
    blockquote: function (text) { return '<blockquote>' + (text.trim() || '…') + '</blockquote>'; },
    list: function (text) {
      var lines = (text.trim() || '…').split(/\r?\n/).filter(function (line) { return line.trim() !== ''; });
      return '<ul>\n' + lines.map(function (line) { return '  <li>' + line.trim() + '</li>'; }).join('\n') + '\n</ul>';
    },
    strong: function (text) { return '<strong>' + (text || '…') + '</strong>'; },
    em: function (text) { return '<em>' + (text || '…') + '</em>'; }
  };

  function changed(area) {
    area.dispatchEvent(new Event('input', { bubbles: true }));
    area.focus();
  }

  // ---- format buttons --------------------------------------------------------------------
  Array.prototype.forEach.call(document.querySelectorAll('[data-editor-bar]'), function (bar) {
    var area = document.querySelector(bar.getAttribute('data-editor-bar'));
    if (!area) {
      return;
    }
    bar.addEventListener('click', function (event) {
      var button = event.target.closest('button');
      if (!button || !bar.contains(button)) {
        return;
      }
      var start = area.selectionStart;
      var end = area.selectionEnd;
      var selected = area.value.slice(start, end);
      var piece = null;
      if (button.hasAttribute('data-block')) {
        var kind = button.getAttribute('data-block');
        if (kind === 'p' && selected.trim() === '') {
          area.value = paragraphs(area.value);
          changed(area);
          return;
        }
        piece = makers[kind](selected);
      } else if (button.hasAttribute('data-inline')) {
        piece = makers[button.getAttribute('data-inline')](selected);
      } else if (button.hasAttribute('data-link')) {
        var url = window.prompt(bar.getAttribute('data-msg-link') || 'URL', 'https://');
        url = url ? url.trim() : '';
        if (!/^(https?:\/\/|mailto:|\/)/i.test(url)) {
          return;
        }
        piece = '<a href="' + url.replace(/"/g, '%22') + '">' + (selected || url) + '</a>';
      }
      if (piece !== null) {
        area.setRangeText(piece, start, end, 'end');
        changed(area);
      }
    });
  });

  // ---- import from a document ----------------------------------------------------------------
  Array.prototype.forEach.call(document.querySelectorAll('[data-import]'), function (box) {
    var form = box.closest('form');
    var fileInput = box.querySelector('[data-import-file]');
    var button = box.querySelector('[data-import-button]');
    var status = box.querySelector('[data-import-status]');
    var area = form ? form.querySelector('#body_html') : null;
    var title = form ? form.querySelector('#title') : null;
    var token = form ? form.querySelector('input[name="csrf_token"]') : null;
    if (!fileInput || !button || !area || !token) {
      return;
    }

    function say(key, fallback) {
      status.textContent = box.getAttribute('data-msg-' + key) || fallback || '';
    }

    button.addEventListener('click', function () {
      var file = fileInput.files && fileInput.files[0];
      if (!file) {
        say('choose');
        return;
      }
      if (file.size > MAX_BYTES) {
        say('file-too-large');
        return;
      }
      var body = new FormData();
      body.append('csrf_token', token.value);
      body.append('file', file);
      button.disabled = true;
      say('working');
      fetch(box.getAttribute('data-import-url'), {
        method: 'POST',
        body: body,
        credentials: 'same-origin',
        headers: { 'Accept': 'application/json' }
      }).then(function (response) {
        return response.json().then(function (data) { return { ok: response.ok, data: data }; });
      }).then(function (result) {
        if (!result.ok) {
          var code = String(result.data.code || '').replace(/_/g, '-');
          say(code, box.getAttribute('data-msg-failed'));
          return;
        }
        if (title && !title.value.trim() && result.data.title) {
          title.value = result.data.title;
        }
        area.value = result.data.html;
        changed(area);
        fileInput.value = '';
        say('done');
      }).catch(function () {
        say('failed');
      }).then(function () {
        button.disabled = false;
      });
    });
  });
})();
