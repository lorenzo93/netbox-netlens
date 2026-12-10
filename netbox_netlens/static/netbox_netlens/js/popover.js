// Prototype-style popover: a small card anchored next to the clicked node/line,
// floating over the canvas (the prototype's .pop), not a sidebar.
(function (NL) {
  'use strict';

  NL.CHECK_LABELS = {
    vlan_mismatch: 'VLAN mismatch',
    native_vlan_mismatch: 'Native VLAN mismatch',
    speed_mismatch: 'Speed mismatch',
    mtu_mismatch: 'MTU mismatch',
    disabled_interface: 'Disabled interface',
    orphan_vlan: 'Orphan VLAN',
    vlan_without_prefix: 'VLAN without prefix',
    ip_outside_prefix: 'IP outside prefix',
    duplicate_ip: 'Duplicate IP',
    unconnected_device: 'Unconnected device',
    planned_object: 'Planned object'
  };

  var pop = null;
  var onClose = null;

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
    // Clicks inside the popover must not reach the canvas (which closes it).
    pop.addEventListener('click', function (event) { event.stopPropagation(); });
    document.addEventListener('keydown', function (event) {
      if (event.key === 'Escape' && pop && !pop.hidden) {
        closePop();
      }
    });
    return pop;
  }

  function closePop() {
    var wasOpen = pop && !pop.hidden;
    if (pop) {
      pop.hidden = true;
    }
    var cb = onClose;
    onClose = null;
    if (wasOpen && cb) {
      cb();
    }
  }

  function vlanDots(ids) {
    var span = NL.el('span', {class: 'nl-vlan-dots'});
    var byId = {};
    ((NL.currentData && NL.currentData.vlans) || []).forEach(function (v) { byId[v.id] = v; });
    ids.forEach(function (id) {
      var v = byId[id];
      var item = NL.el('span', {class: 'nl-vlan-dot-item', title: v && v.name ? v.name : ''});
      var dot = NL.el('span', {class: 'nl-dot'});
      dot.style.background = v ? v.color : 'var(--nl-muted)';
      item.appendChild(dot);
      item.appendChild(document.createTextNode(v ? String(v.vid) : id));
      span.appendChild(item);
    });
    return span;
  }

  function cellContent(td, cell) {
    if (cell && typeof cell === 'object' && cell.text !== undefined) {
      if (cell.url) {
        td.appendChild(NL.el('a', {href: cell.url, target: '_blank', rel: 'noopener', text: cell.text}));
      } else {
        td.textContent = cell.text;
      }
      td.title = cell.text;
    } else {
      td.textContent = cell === null || cell === undefined ? '' : cell;
      td.title = td.textContent;
    }
  }

  function warningText(warning) {
    if (warning && typeof warning === 'object') {
      return {label: NL.CHECK_LABELS[warning.check] || warning.check, message: warning.message || ''};
    }
    return {label: NL.CHECK_LABELS[warning] || warning, message: ''};
  }

  // Build the popover content from a card dict ({title, subtitle, status,
  // url, fields, sections, warnings, custom}).
  function fillBody(body, card) {
    body.textContent = '';
    var fields = (card.fields || []).filter(function (f) {
      return (f.value !== null && f.value !== undefined && f.value !== '') || (f.vlans && f.vlans.length);
    });
    if (fields.length) {
      var kv = NL.el('div', {class: 'nl-kv'});
      fields.forEach(function (field) {
        kv.appendChild(NL.el('span', {class: 'nl-kv-k', text: field.label}));
        var v = NL.el('span', {class: 'nl-kv-v'});
        if (field.vlans && field.vlans.length) {
          v.appendChild(vlanDots(field.vlans));
        } else if (field.url) {
          v.appendChild(NL.el('a', {href: field.url, target: '_blank', rel: 'noopener', text: String(field.value)}));
        } else {
          v.textContent = String(field.value);
        }
        kv.appendChild(v);
      });
      body.appendChild(kv);
    }
    (card.sections || []).forEach(function (section) {
      body.appendChild(NL.el('div', {class: 'nl-pop-sec', text: section.title}));
      if (!section.rows || !section.rows.length) {
        return;
      }
      var table = NL.el('table', {class: 'nl-pop-table' + (section.mono ? ' nl-mono' : '')});
      if (section.widths) {
        var cg = NL.el('colgroup');
        section.widths.forEach(function (w) {
          var col = NL.el('col');
          col.style.width = w + '%';
          cg.appendChild(col);
        });
        table.appendChild(cg);
      }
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
          cellContent(td, cell);
          tr.appendChild(td);
        });
        table.appendChild(tr);
      });
      body.appendChild(table);
    });
    (card.warnings || []).forEach(function (warning) {
      var w = warningText(warning);
      var div = NL.el('div', {class: 'nl-pop-warn'});
      div.appendChild(NL.el('strong', {text: w.label}));
      if (w.message) {
        div.appendChild(document.createTextNode(' ' + w.message));
      }
      body.appendChild(div);
    });
    if (card.custom) {
      body.appendChild(card.custom);
    }
    if (card.url) {
      var link = NL.el('a', {href: card.url, target: '_blank', rel: 'noopener'},
                       [(NL.CONFIG.strings.open_in_netbox || 'Open in NetBox') + ' ↗']);
      body.appendChild(NL.el('p', {class: 'nl-pop-link'}, [link]));
    }
  }

  // Open the popover near the click point. `anchor` is a (mouse) event, an
  // element or {clientX, clientY}. `closeCb` runs once when it closes.
  function open(card, anchor, closeCb) {
    var el = ensurePop();
    if (!el || !card) {
      return;
    }
    // Replacing the content of an open popover is not a close: keep the
    // previous callback from firing, the caller installs its own.
    onClose = null;
    var title = document.getElementById('netlens-pop-title');
    var sub = document.getElementById('netlens-pop-sub');
    var body = document.getElementById('netlens-pop-body');
    var status = document.getElementById('netlens-pop-status');
    if (!title || !sub || !body) {
      return;
    }
    title.textContent = card.title || '';
    title.title = card.title || '';
    sub.textContent = card.subtitle || '';
    if (status) {
      status.hidden = !card.status;
      status.textContent = card.status || '';
      status.className = 'nl-badge ' + (card.status_ok ? 'nl-badge-ok' : 'nl-badge-warn');
    }
    fillBody(body, card);
    el.hidden = false;
    el.scrollTop = 0;
    onClose = closeCb || null;
    position(el, anchor);
  }

  function position(el, anchor) {
    var wrap = el.offsetParent || el.parentElement;
    if (!wrap) {
      return;
    }
    var wr = wrap.getBoundingClientRect();
    var narrow = wr.width < 420;
    var width = narrow ? Math.max(200, wr.width - 16) : 320;
    el.style.width = width + 'px';
    el.style.maxHeight = Math.max(160, wr.height - 16) + 'px';
    var point;
    if (anchor && anchor.clientX !== undefined) {
      point = {x: anchor.clientX, y: anchor.clientY};
    } else if (anchor && anchor.getBoundingClientRect) {
      var r = anchor.getBoundingClientRect();
      point = {x: r.left, y: r.bottom};
    } else {
      point = {x: wr.left + 40, y: wr.top + 40};
    }
    var x = point.x - wr.left + 14;
    var y = point.y - wr.top + 14;
    if (x + width > wr.width) {
      x = point.x - wr.left - width - 14;
    }
    var h = el.offsetHeight;
    if (y + h > wr.height) {
      y = Math.max(8, wr.height - h - 8);
    }
    x = Math.max(8, Math.min(x, wr.width - width - 8));
    el.style.left = (narrow ? 8 : x) + 'px';
    el.style.top = Math.max(8, y) + 'px';
  }

  NL.popover = {
    open: open,
    close: closePop,
    isOpen: function () { return !!pop && !pop.hidden; }
  };
})(window.NetLens = window.NetLens || {});
