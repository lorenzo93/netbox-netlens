(function (NL) {
  'use strict';

  NL.state = {
    view: 'physical',
    selectedVlan: null,
    showIfNames: true,
    showIps: false,
    savePositions: false,
    expandedGroups: new Set()
  };

  function csrfToken() {
    // NetBox's base template sets window.CSRF_TOKEN (the csrftoken cookie is
    // HttpOnly, so it is not readable from JS).
    return window.CSRF_TOKEN || '';
  }

  NL.savePositionsDebounced = NL.debounce(function (view, positions) {
    fetch('/api/plugins/netlens/layouts/' + view + '/', {
      method: 'PUT',
      credentials: 'same-origin',
      headers: {
        'Content-Type': 'application/json',
        'Accept': 'application/json',
        'X-CSRFToken': csrfToken()
      },
      body: JSON.stringify({positions: positions})
    }).catch(function () { /* ignore; positions stay local */ });
  }, 1000);

  function urlParams() {
    var params = new URLSearchParams(window.location.search);
    return params;
  }

  function syncUrl() {
    var params = urlParams();
    if (NL.state.selectedVlan) {
      params.set('vlan', NL.state.selectedVlan);
    } else {
      params.delete('vlan');
    }
    var url = window.location.pathname + '?' + params.toString();
    window.history.replaceState(null, '', url);
  }

  function renderToolbar(data) {
    // VLAN chips (prototype style: "All VLANs" + one per VLAN). Clicking a chip
    // highlights the links that carry it and dims the rest; clicking it again
    // (or "All VLANs") clears the selection.
    var chips = document.getElementById('netlens-vlan-chips');
    if (chips) {
      chips.textContent = '';
      var allChip = NL.el('button', {
        type: 'button',
        class: 'btn btn-sm btn-outline-secondary me-1 nl-chip',
        text: NL.CONFIG.strings.all_vlans || 'All VLANs'
      });
      allChip.addEventListener('click', function () {
        NL.state.selectedVlan = null;
        syncUrl();
        render();
      });
      chips.appendChild(allChip);
      (data.vlans || []).forEach(function (vlan) {
        var chip = NL.el('button', {
          type: 'button',
          class: 'btn btn-sm btn-outline-secondary me-1 nl-chip',
          text: 'VLAN ' + vlan.vid,
          'data-vid': String(vlan.vid)
        });
        chip.style.borderColor = vlan.color;
        chip.addEventListener('click', function () {
          NL.state.selectedVlan = NL.state.selectedVlan === 'vlan:' + vlan.vid ? null : 'vlan:' + vlan.vid;
          syncUrl();
          render();
        });
        chips.appendChild(chip);
      });
      syncChipStyles(chips);
    }

    var findingsBtn = document.getElementById('netlens-findings');
    if (findingsBtn) {
      var count = (data.findings || []).length;
      findingsBtn.hidden = count === 0;
      findingsBtn.querySelector('.badge').textContent = count;
      findingsBtn.onclick = function () {
        NL.popover.open(findingsCard(data), findingsBtn);
      };
    }

    var ifNames = document.getElementById('netlens-if-names');
    if (ifNames) {
      ifNames.checked = NL.state.showIfNames;
      ifNames.onchange = function () {
        NL.state.showIfNames = ifNames.checked;
        render();
      };
    }
    var ips = document.getElementById('netlens-ips');
    if (ips) {
      ips.checked = NL.state.showIps;
      ips.onchange = function () {
        NL.state.showIps = ips.checked;
        render();
      };
    }
    var savePos = document.getElementById('netlens-save-positions');
    if (savePos) {
      savePos.checked = NL.state.savePositions;
      savePos.onchange = function () {
        NL.state.savePositions = savePos.checked;
      };
    }
    var resetPos = document.getElementById('netlens-reset-positions');
    if (resetPos) {
      resetPos.onclick = function () {
        fetch('/api/plugins/netlens/layouts/physical/', {
          method: 'DELETE',
          credentials: 'same-origin',
          headers: {'X-CSRFToken': csrfToken()}
        }).then(function () {
          load();
        }).catch(function () { /* ignore */ });
      };
    }

    var fit = document.getElementById('netlens-fit');
    if (fit) {
      fit.onclick = function () {
        if (NL.fitButton) {
          NL.fitButton();
        }
      };
    }

    var exportSvg = document.getElementById('netlens-export-svg');
    if (exportSvg) {
      exportSvg.onclick = function (event) {
        event.preventDefault();
        NL.exportSvg();
      };
    }
    var exportPng = document.getElementById('netlens-export-png');
    if (exportPng) {
      exportPng.onclick = function (event) {
        event.preventDefault();
        NL.exportPng();
      };
    }
    var exportPdf = document.getElementById('netlens-export-pdf');
    if (exportPdf) {
      exportPdf.onclick = function (event) {
        event.preventDefault();
        NL.exportPdf();
      };
    }

    var saveDefaults = document.getElementById('netlens-save-defaults');
    if (saveDefaults) {
      saveDefaults.onclick = function () {
        var options = {};
        document.querySelectorAll('#netlens-filter-form input[type="checkbox"]').forEach(function (box) {
          if (box.name) {
            options[box.name] = box.checked;
          }
        });
        fetch('/api/plugins/netlens/preferences/', {
          method: 'PUT',
          credentials: 'same-origin',
          headers: {
            'Content-Type': 'application/json',
            'Accept': 'application/json',
            'X-CSRFToken': csrfToken()
          },
          body: JSON.stringify({options: options})
        }).catch(function () { /* ignore */ });
      };
    }
  }

  function findingsCard(data) {
    var body = NL.el('div', {});
    (data.findings || []).forEach(function (finding) {
      var row = NL.el('div', {class: 'alert alert-warning py-1 mb-1'});
      row.appendChild(NL.el('strong', {
        class: 'me-1',
        text: NL.CHECK_LABELS[finding.check] || finding.check
      }));
      row.appendChild(document.createTextNode(finding.message));
      row.appendChild(NL.el('div', {class: 'small text-muted', text: (finding.objects || []).join(', ')}));
      body.appendChild(row);
    });
    return {
      title: NL.CONFIG.strings.findings,
      subtitle: '',
      url: null,
      fields: [],
      sections: [],
      warnings: [],
      custom: body
    };
  }

  var currentData = null;
  NL.rerender = function () { render(); };

  // Single visualization (like the prototype's Physical view): node boxes,
  // cable links and the VLAN chips all live on one canvas; the separate
  // Logical bar diagram was removed from the UI per user request.
  function syncChipStyles(chips) {
    chips.querySelectorAll('.nl-chip').forEach(function (chip) {
      var vid = chip.getAttribute('data-vid');
      var on = vid === null ? NL.state.selectedVlan === null
                            : NL.state.selectedVlan === 'vlan:' + vid;
      chip.classList.toggle('nl-chip-on', on);
    });
  }

  function render() {
    if (!currentData) {
      return;
    }
    var container = document.getElementById('netlens-canvas');
    if (!container) {
      return;
    }
    var chips = document.getElementById('netlens-vlan-chips');
    if (chips) {
      syncChipStyles(chips);
    }
    NL.physical.render(container, currentData, NL.state);
  }

  function load() {
    var container = document.getElementById('netlens-canvas');
    if (!container) {
      return;
    }
    var params = Object.fromEntries(urlParams().entries());
    delete params.view;

    // Empty-scope rule (§4.2): no device-filter params -> stop.
    var hasFilter = Object.keys(params).some(function (key) {
      return key !== 'view' && key !== 'count_only' && key !== 'vlan';
    });

    if (!hasFilter) {
      container.textContent = NL.CONFIG.strings.empty_scope;
      currentData = null;
      return;
    }

    container.textContent = NL.CONFIG.strings.loading;
    NL.fetchGraph(Object.assign({}, params, {count_only: '1'})).then(function (count) {
      if (count.device_count > NL.CONFIG.warn_threshold) {
        if (!window.confirm(NL.CONFIG.strings.confirm_large.replace('{n}', count.device_count))) {
          container.textContent = '';
          currentData = null;
          return null;
        }
      }
      return NL.fetchGraph(params);
    }).then(function (data) {
      if (!data) {
        return;
      }
      currentData = data;
      renderToolbar(data);
      render();
    }).catch(function (err) {
      container.textContent = NL.CONFIG.strings.error + ' ' + err;
    });
  }

  NL.NL_TABS = {
    show: function (name) {
      document.querySelectorAll('#netlens-tabs [data-nl-tab]').forEach(function (btn) {
        var active = btn.getAttribute('data-nl-tab') === name;
        btn.classList.toggle('active', active);
        btn.setAttribute('aria-selected', active ? 'true' : 'false');
      });
      document.querySelectorAll('#netlens-pane-filters, #netlens-pane-drawing').forEach(function (pane) {
        var active = pane.id === 'netlens-pane-' + name;
        pane.classList.toggle('show', active);
        pane.classList.toggle('active', active);
      });
      if (name === 'drawing') {
        // Give the pane its layout, then fit the drawing.
        if (NL.fitButton) {
          NL.fitButton();
        }
      }
    },
    current: function () {
      var active = document.querySelector('#netlens-tabs [data-nl-tab].active');
      return active ? active.getAttribute('data-nl-tab') : 'filters';
    }
  };

  function onFilterApply() {
    // Rebuild the URL from the filter form's fields so the graph fetch sees the
    // new values without a page navigation. Device-filter params that are not
    // in the form (e.g. a `site` filter from a link) are preserved from the
    // current URL, so Apply never silently widens the scope to empty.
    var form = document.getElementById('netlens-filter-form');
    if (form) {
      var formNames = {};
      form.querySelectorAll('input[name], select[name], textarea[name]').forEach(function (field) {
        if (field.name && field.name !== 'csrfmiddlewaretoken') {
          formNames[field.name] = true;
        }
      });
      var params = new URLSearchParams();
      // Preserve untouched device filters already present in the URL.
      urlParams().forEach(function (value, key) {
        if (!(key in formNames) && key !== 'view' && key !== 'count_only') {
          params.set(key, value);
        }
      });
      form.querySelectorAll('input[name], select[name], textarea[name]').forEach(function (field) {
        if (field.disabled || field.name === 'csrfmiddlewaretoken') {
          return;
        }
        var value = field.type === 'checkbox' ? (field.checked ? '1' : '') : field.value;
        if (value) {
          params.set(field.name, value);
        }
      });
      window.history.replaceState(null, '', window.location.pathname + '?' + params.toString());
    }
    load();
    NL.NL_TABS.show('drawing');
  }

  document.addEventListener('DOMContentLoaded', function () {
    NL.CONFIG = JSON.parse(document.getElementById('netlens-config').textContent);
    // The django-debug-toolbar panel overlays the page in dev; hide it.
    var debugRoot = document.getElementById('djDebugRoot');
    if (debugRoot) {
      debugRoot.style.display = 'none';
    }
    var params = urlParams();
    NL.state.selectedVlan = params.get('vlan');

    // Tab navigation: the "Filters" tab holds the form; "Apply" jumps to the
    // drawing tab and loads the graph.
    document.querySelectorAll('#netlens-tabs [data-nl-tab]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        NL.NL_TABS.show(btn.getAttribute('data-nl-tab'));
      });
    });
    var applyBtn = document.getElementById('netlens-apply');
    if (applyBtn) {
      applyBtn.addEventListener('click', function (event) {
        event.preventDefault();
        onFilterApply();
      });
    }
    load();
  });
})(window.NetLens = window.NetLens || {});