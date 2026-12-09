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

  function open(card) {
    if (!card) {
      return;
    }
    var body = document.getElementById('netlens-card-body');
    var title = document.getElementById('netlens-card-label');
    if (!body || !title) {
      return;
    }
    body.textContent = '';
    title.textContent = '';
    title.appendChild(document.createTextNode(card.title || ''));
    if (card.check) {
      title.appendChild(NL.el('span', {
        class: 'badge text-bg-warning ms-2',
        text: NL.CHECK_LABELS[card.check] || card.check
      }));
    }

    if (card.url) {
      var link = NL.el('a', {href: card.url, target: '_blank', rel: 'noopener'},
                       [NL.CONFIG.strings.open_in_netbox || 'Open in NetBox']);
      body.appendChild(NL.el('p', {}, [link]));
    }

    if (card.fields && card.fields.length) {
      var table = NL.el('table', {class: 'table table-sm'});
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
      body.appendChild(NL.el('h6', {text: section.title}));
      if (!section.rows || !section.rows.length) {
        return;
      }
      var table = NL.el('table', {class: 'table table-sm'});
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
      var div = NL.el('div', {class: 'alert alert-warning py-1'});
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

    show(true);
  }

  function close() {
    show(false);
  }

  // NetBox's netbox.js bundle does not expose a `bootstrap` global, so the
  // offcanvas is toggled with classes + a manual backdrop.
  function show(visible) {
    var el = document.getElementById('netlens-card');
    if (!el) {
      return;
    }
    el.classList.toggle('showing', visible);
    el.classList.toggle('show', visible);
    document.querySelectorAll('.offcanvas-backdrop').forEach(function (b) { b.remove(); });
    if (visible) {
      var backdrop = document.createElement('div');
      backdrop.className = 'offcanvas-backdrop fade show';
      backdrop.addEventListener('click', close);
      document.body.appendChild(backdrop);
    }
  }

  NL.cards = {open: open, close: close};
  NL.closeCard = close;
})(window.NetLens = window.NetLens || {});