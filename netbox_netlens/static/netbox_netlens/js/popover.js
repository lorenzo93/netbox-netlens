// Prototype-style popover: a small card anchored next to the clicked node/line,
// positioned over the canvas (like the prototype's .pop), not a sidebar.
(function (NL) {
  'use strict';

  var pop = null;

  function ensurePop() {
    if (pop) {
      return pop;
    }
    pop = document.getElementById('netlens-pop');
    if (!pop) {
      return null;
    }
    var close = document.getElementById('netlens-pop-close');
    if (close) {
      close.addEventListener('click', function (event) {
        event.stopPropagation();
        closePop();
      });
    }
    return pop;
  }

  function closePop() {
    if (pop) {
      pop.hidden = true;
    }
    if (NL.cards) {
      NL.cards.close();
    }
  }

  // Build the popover content from a card dict ({title, subtitle, url,
  // fields, sections, warnings, custom}).
  function fillBody(body, card) {
    body.textContent = '';
    if (card.url) {
      var link = NL.el('a', {href: card.url, target: '_blank', rel: 'noopener'},
                       [NL.CONFIG.strings.open_in_netbox || 'Open in NetBox']);
      body.appendChild(NL.el('p', {class: 'nl-pop-link'}, [link]));
    }
    if (card.fields && card.fields.length) {
      var table = NL.el('table', {class: 'nl-pop-table'});
      card.fields.forEach(function (field) {
        var row = NL.el('tr');
        row.appendChild(NL.el('th', {text: field.label}));
        var cell = NL.el('td');
        if (field.url) {
          cell.appendChild(NL.el('a', {href: field.url, target: '_blank', rel: 'noopener',
                                       text: field.value === null || field.value === undefined ? '' : field.value}));
        } else {
          cell.textContent = field.value === null || field.value === undefined ? '' : field.value;
        }
        row.appendChild(cell);
        table.appendChild(row);
      });
      body.appendChild(table);
    }
    (card.sections || []).forEach(function (section) {
      body.appendChild(NL.el('div', {class: 'nl-pop-sec', text: section.title}));
      if (!section.rows || !section.rows.length) {
        return;
      }
      var table = NL.el('table', {class: 'nl-pop-table'});
      if (section.columns) {
        var head = NL.el('tr');
        section.columns.forEach(function (column) {
          head.appendChild(NL.el('th', {text: column}));
        });
        table.appendChild(head);
      }
      section.rows.forEach(function (row) {
        var tr = NL.el('tr');
        row.forEach(function (cell) {
          var td = NL.el('td');
          if (cell && typeof cell === 'object' && cell.text !== undefined) {
            if (cell.url) {
              td.appendChild(NL.el('a', {href: cell.url, target: '_blank', rel: 'noopener', text: cell.text}));
            } else {
              td.textContent = cell.text;
            }
          } else {
            td.textContent = cell === null || cell === undefined ? '' : cell;
          }
          tr.appendChild(td);
        });
        table.appendChild(tr);
      });
      body.appendChild(table);
    });
    (card.warnings || []).forEach(function (warning) {
      var div = NL.el('div', {class: 'nl-pop-warn'});
      if (typeof warning === 'object' && warning !== null) {
        div.appendChild(NL.el('strong', {
          class: 'me-1',
          text: NL.CHECK_LABELS[warning.check] || warning.check
        }));
        div.appendChild(document.createTextNode(': ' + (warning.message || '')));
      } else {
        div.textContent = warning;
      }
      body.appendChild(div);
    });
    if (card.custom) {
      body.appendChild(card.custom);
    }
  }

  // Open the popover near the click point. `anchor` is an event or an element.
  function open(card, anchor) {
    var el = ensurePop();
    if (!el || !card) {
      return;
    }
    var title = document.getElementById('netlens-pop-title');
    var sub = document.getElementById('netlens-pop-sub');
    var body = document.getElementById('netlens-pop-body');
    if (!title || !sub || !body) {
      return;
    }
    title.textContent = card.title || '';
    sub.textContent = card.subtitle || '';
    fillBody(body, card);
    el.hidden = false;

    // Position: 14px right/below the anchor, clamped inside the canvas.
    var wrap = document.getElementById('netlens-canvas');
    if (!wrap) {
      return;
    }
    var wrapRect = wrap.getBoundingClientRect();
    var point = anchor && anchor.clientX !== undefined
      ? {x: anchor.clientX, y: anchor.clientY}
      : (anchor && anchor.getBoundingClientRect
          ? (function (r) { return {x: r.left + r.width / 2, y: r.top + r.height / 2}; })(anchor.getBoundingClientRect())
          : {x: wrapRect.left + 40, y: wrapRect.top + 40});
    var x = point.x - wrapRect.left + 14;
    var y = point.y - wrapRect.top + 14;
    if (x + 320 > wrapRect.width) {
      x = point.x - wrapRect.left - 334;
    }
    x = Math.max(0, Math.min(x, Math.max(0, wrapRect.width - 320)));
    y = Math.max(0, y);
    el.style.left = x + 'px';
    el.style.top = y + 'px';
  }

  NL.popover = {open: open, close: closePop};
})(window.NetLens = window.NetLens || {});