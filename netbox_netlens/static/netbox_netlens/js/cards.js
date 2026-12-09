(function (NL) {
  'use strict';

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
    title.textContent = card.title || '';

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
      body.appendChild(NL.el('div', {class: 'alert alert-warning py-1', text: warning}));
    });

    var offcanvas = bootstrap.Offcanvas.getOrCreateInstance(document.getElementById('netlens-card'));
    offcanvas.show();
  }

  NL.cards = {open: open};
})(window.NetLens = window.NetLens || {});