(function (NL) {
  'use strict';

  NL.state = {
    view: 'physical',
    selectedVlan: null,
    showIfNames: true,
    showIps: false,
    showTunnels: true,
    showVms: false,
    savePositions: false,
    expandedGroups: new Set()
  };

  // Params that are not device filters (mirror of graph.RESERVED on the server
  // plus the client-only `vlan` chip selection). Kept in the page config.
  function reservedParams() {
    var list = (NL.CONFIG && NL.CONFIG.reserved) || [];
    var set = {vlan: true};
    list.forEach(function (k) { set[k] = true; });
    return set;
  }

  function csrfToken() {
    // NetBox's base template sets window.CSRF_TOKEN (the csrftoken cookie is
    // HttpOnly, so it is not readable from JS).
    return window.CSRF_TOKEN || '';
  }

  function api(method, url, body) {
    var headers = {'Accept': 'application/json', 'X-CSRFToken': csrfToken()};
    if (body !== undefined) {
      headers['Content-Type'] = 'application/json';
    }
    return fetch(url, {
      method: method,
      credentials: 'same-origin',
      headers: headers,
      body: body === undefined ? undefined : JSON.stringify(body)
    }).then(function (response) {
      if (!response.ok) {
        throw new Error(response.status + ' ' + response.statusText);
      }
      return response;
    });
  }

  function toast(message, kind) {
    var host = document.getElementById('netlens-toast');
    if (!host) {
      return;
    }
    host.textContent = message;
    host.className = 'nl-toast nl-toast-' + (kind || 'ok');
    host.hidden = false;
    clearTimeout(toast.timer);
    toast.timer = setTimeout(function () { host.hidden = true; }, 2500);
  }
  NL.toast = toast;

  NL.savePositionsDebounced = NL.debounce(function (view, positions) {
    api('PUT', NL.CONFIG.api.layouts + view + '/', {positions: positions})
      .catch(function () { toast(NL.CONFIG.strings.save_failed, 'error'); });
  }, 800);

  function urlParams() {
    return new URLSearchParams(window.location.search);
  }

  function syncUrl() {
    var params = urlParams();
    if (NL.state.selectedVlan) {
      params.set('vlan', NL.state.selectedVlan);
    } else {
      params.delete('vlan');
    }
    window.history.replaceState(null, '', window.location.pathname + '?' + params.toString());
  }

  function hasScope(params) {
    var reserved = reservedParams();
    var found = false;
    params.forEach(function (value, key) {
      if (!reserved[key] && value !== '') {
        found = true;
      }
    });
    return found;
  }

  // --- canvas messages (empty scope, loading, errors, no results) ----------
  function showMessage(text, kind) {
    var container = document.getElementById('netlens-canvas');
    if (!container) {
      return;
    }
    container.textContent = '';
    var box = NL.el('div', {class: 'nl-message nl-message-' + (kind || 'info')});
    box.appendChild(NL.el('div', {text: text}));
    if (kind === 'empty') {
      var btn = NL.el('button', {type: 'button', class: 'btn btn-sm btn-primary mt-2',
                                 text: NL.CONFIG.strings.open_filters});
      btn.addEventListener('click', function () { NL.NL_TABS.show('filters'); });
      box.appendChild(btn);
    }
    container.appendChild(box);
  }

  // --- toolbar -------------------------------------------------------------
  function renderChips(data) {
    var chips = document.getElementById('netlens-vlan-chips');
    if (!chips) {
      return;
    }
    chips.textContent = '';
    var vlans = data.vlans || [];
    chips.hidden = vlans.length === 0;
    var allChip = NL.el('button', {
      type: 'button', class: 'nl-chip', text: NL.CONFIG.strings.all_vlans || 'All VLANs'
    });
    allChip.addEventListener('click', function () {
      NL.state.selectedVlan = null;
      syncUrl();
      render();
    });
    chips.appendChild(allChip);
    vlans.forEach(function (vlan) {
      var key = chipKey(vlan);
      var chip = NL.el('button', {
        type: 'button', class: 'nl-chip', 'data-vid': String(vlan.vid), 'data-key': key,
        title: (NL.CONFIG.strings.vlan || 'VLAN') + ' ' + vlan.vid + (vlan.name ? ' · ' + vlan.name : '') +
               (vlan.site ? ' · ' + vlan.site : '')
      });
      chip.style.setProperty('--nl-chip-color', vlan.color);
      // The border carries the VLAN color (the UI tests read it from there).
      chip.style.borderColor = vlan.color;
      var dot = NL.el('span', {class: 'nl-dot'});
      dot.style.background = vlan.color;
      chip.appendChild(dot);
      chip.appendChild(NL.el('span', {class: 'nl-chip-vid', text: String(vlan.vid)}));
      if (vlan.name) {
        chip.appendChild(NL.el('span', {class: 'nl-chip-name', text: vlan.name}));
      }
      // Same VID and name in two sites: say whose this one is.
      if (vlan.qualifier) {
        chip.appendChild(NL.el('span', {class: 'nl-chip-site', text: vlan.qualifier}));
      }
      chip.addEventListener('click', function () {
        NL.state.selectedVlan = NL.state.selectedVlan === key ? null : key;
        syncUrl();
        render();
      });
      chips.appendChild(chip);
    });
    syncChipStyles();
  }

  // What selecting a chip puts in the URL: `vlan:<vid>`, or with a site (or
  // id) when two VLANs in the drawing share the VID (server-side `key`).
  function chipKey(vlan) {
    return vlan.key || 'vlan:' + vlan.vid;
  }
  NL.chipKey = chipKey;

  function syncChipStyles() {
    document.querySelectorAll('#netlens-vlan-chips .nl-chip').forEach(function (chip) {
      var key = chip.getAttribute('data-key');
      var on = key === null ? NL.state.selectedVlan === null
                            : NL.state.selectedVlan === key;
      chip.classList.toggle('nl-chip-on', on);
      chip.setAttribute('aria-pressed', on ? 'true' : 'false');
    });
  }

  function syncGroupButton() {
    var btn = document.getElementById('netlens-collapse-groups');
    if (btn) {
      var n = NL.state.expandedGroups.size;
      btn.hidden = n === 0;
      var count = btn.querySelector('.nl-count');
      if (count) {
        count.textContent = n;
      }
    }
  }

  function renderFindList(data) {
    var list = document.getElementById('netlens-find-list');
    if (!list) {
      return;
    }
    list.textContent = '';
    (data.nodes || []).map(function (n) { return n.label; }).sort().forEach(function (label) {
      list.appendChild(NL.el('option', {value: label}));
    });
  }

  // Find a device by (part of) its name, pan to it and open its card.
  function findDevice(query) {
    var data = NL.currentData;
    query = String(query || '').trim().toLowerCase();
    if (!data || !query) {
      return;
    }
    var nodes = data.nodes || [];
    var hit = nodes.find(function (n) { return n.label.toLowerCase() === query; }) ||
              nodes.find(function (n) { return n.label.toLowerCase().indexOf(query) !== -1; });
    if (!hit || !NL.physical.focus(hit.id)) {
      toast(NL.CONFIG.strings.not_found, 'info');
    }
  }

  function renderToolbar(data) {
    renderChips(data);
    renderFindList(data);

    // The VPN tunnels switch only shows when the drawing has tunnels.
    var tunnels = document.getElementById('netlens-tunnels');
    if (tunnels) {
      tunnels.closest('.form-check').hidden = !(data.lines || []).some(function (l) {
        return l.kind === 'tunnel';
      });
    }

    // The VM switch only shows when VMs run on a drawn device.
    var vms = document.getElementById('netlens-vms');
    if (vms) {
      vms.closest('.form-check').hidden = !(data.nodes || []).some(function (n) {
        return n.kind === 'vm';
      });
    }

    var findingsBtn = document.getElementById('netlens-findings');
    if (findingsBtn) {
      var count = (data.findings || []).length;
      findingsBtn.hidden = count === 0;
      findingsBtn.querySelector('.nl-count').textContent = count;
    }
  }

  function findingsCard(data) {
    var body = NL.el('div', {class: 'nl-findings'});
    var groups = {};
    (data.findings || []).forEach(function (f) {
      (groups[f.check] = groups[f.check] || []).push(f);
    });
    Object.keys(groups).forEach(function (check) {
      var details = NL.el('details', {class: 'nl-finding-group'});
      if (Object.keys(groups).length <= 3) {
        details.open = true;
      }
      var summary = NL.el('summary');
      summary.appendChild(NL.el('span', {text: NL.CHECK_LABELS[check] || check}));
      summary.appendChild(NL.el('span', {class: 'nl-finding-count', text: String(groups[check].length)}));
      details.appendChild(summary);
      groups[check].forEach(function (finding) {
        var target = (finding.objects || [])[0];
        var row = NL.el('button', {type: 'button', class: 'nl-finding', text: finding.message});
        row.addEventListener('click', function (event) {
          event.stopPropagation();
          if (target && target.indexOf('vlan:') === 0) {
            var vlan = (data.vlans || []).find(function (v) { return v.id === target; });
            if (vlan) {
              NL.popover.close();
              NL.state.selectedVlan = chipKey(vlan);
              syncUrl();
              render();
              return;
            }
          }
          if (!target || !NL.physical.focus(target)) {
            toast(NL.CONFIG.strings.not_drawn, 'info');
          }
        });
        details.appendChild(row);
      });
      body.appendChild(details);
    });
    return {
      title: NL.CONFIG.strings.findings,
      subtitle: NL.CONFIG.strings.findings_hint,
      fields: [], sections: [], warnings: [],
      custom: body
    };
  }

  function wireControls() {
    var findingsBtn = document.getElementById('netlens-findings');
    if (findingsBtn) {
      findingsBtn.addEventListener('click', function (event) {
        event.stopPropagation();
        if (NL.currentData) {
          NL.popover.open(findingsCard(NL.currentData), findingsBtn);
        }
      });
    }
    var ifNames = document.getElementById('netlens-if-names');
    if (ifNames) {
      ifNames.checked = NL.state.showIfNames;
      ifNames.addEventListener('change', function () {
        NL.state.showIfNames = ifNames.checked;
        render();
      });
    }
    var ips = document.getElementById('netlens-ips');
    if (ips) {
      ips.checked = NL.state.showIps;
      ips.addEventListener('change', function () {
        NL.state.showIps = ips.checked;
        render();
        // Say so instead of silently drawing nothing new.
        var nodes = (NL.currentData && NL.currentData.nodes) || [];
        if (ips.checked && nodes.length && !nodes.some(function (n) { return n.ip || n.primary_ip; })) {
          toast(NL.CONFIG.strings.no_ips, 'info');
        }
      });
    }
    var tunnelsSwitch = document.getElementById('netlens-tunnels');
    if (tunnelsSwitch) {
      tunnelsSwitch.checked = NL.state.showTunnels;
      tunnelsSwitch.addEventListener('change', function () {
        NL.state.showTunnels = tunnelsSwitch.checked;
        render();
      });
    }
    var vmsSwitch = document.getElementById('netlens-vms');
    if (vmsSwitch) {
      vmsSwitch.checked = NL.state.showVms;
      vmsSwitch.addEventListener('change', function () {
        NL.state.showVms = vmsSwitch.checked;
        // VMs get a row of their own: lay the drawing out again.
        NL.physical.relayout();
        render();
      });
    }
    var savePos = document.getElementById('netlens-save-positions');
    if (savePos) {
      savePos.checked = NL.state.savePositions;
      savePos.addEventListener('change', function () {
        NL.state.savePositions = savePos.checked;
        api('PUT', NL.CONFIG.api.preferences, {save_positions: savePos.checked}).catch(function () {});
        if (savePos.checked) {
          // Persist what the user has already arranged.
          var manual = NL.physical.manualPositions();
          if (Object.keys(manual).length) {
            NL.savePositionsDebounced(NL.state.view, manual);
          }
          toast(NL.CONFIG.strings.positions_saved, 'ok');
        }
      });
    }
    var resetPos = document.getElementById('netlens-reset-positions');
    if (resetPos) {
      resetPos.addEventListener('click', function () {
        api('DELETE', NL.CONFIG.api.layouts + NL.state.view + '/').catch(function () {});
        if (NL.currentData) {
          NL.currentData.positions = {};
        }
        NL.popover.close();
        NL.physical.resetLayout();
      });
    }
    var collapse = document.getElementById('netlens-collapse-groups');
    if (collapse) {
      collapse.addEventListener('click', function () {
        NL.state.expandedGroups.clear();
        render();
      });
    }
    var bind = function (id, fn) {
      var el = document.getElementById(id);
      if (el) {
        el.addEventListener('click', function (event) {
          event.preventDefault();
          event.stopPropagation();
          fn();
        });
      }
    };
    bind('netlens-fit', function () { NL.physical.fit(true, true); });
    bind('netlens-zoom-in', function () { NL.physical.zoomBy(1.3); });
    bind('netlens-zoom-out', function () { NL.physical.zoomBy(1 / 1.3); });
    bind('netlens-export-svg', function () { NL.exportSvg(); });
    bind('netlens-export-png', function () { NL.exportPng(); });
    bind('netlens-export-pdf', function () { NL.exportPdf(); });

    var find = document.getElementById('netlens-find');
    if (find) {
      find.addEventListener('keydown', function (event) {
        if (event.key === 'Enter') {
          event.preventDefault();
          findDevice(find.value);
        }
      });
      // Picking a suggestion from the datalist fires `input` with the full name.
      find.addEventListener('input', function (event) {
        var exact = NL.currentData && (NL.currentData.nodes || []).some(function (n) {
          return n.label === find.value;
        });
        if (exact && event.inputType !== 'insertText') {
          findDevice(find.value);
        }
      });
    }

    var saveDefaults = document.getElementById('netlens-save-defaults');
    if (saveDefaults) {
      saveDefaults.addEventListener('click', function () {
        var options = {};
        (NL.CONFIG.option_params || []).forEach(function (name) {
          var boxes = document.querySelectorAll('#netlens-filter-form input[name="' + name + '"]');
          if (boxes.length === 1 && boxes[0].type === 'checkbox') {
            options[name] = boxes[0].checked;
          }
        });
        api('PUT', NL.CONFIG.api.preferences, {options: options})
          .then(function () { toast(NL.CONFIG.strings.defaults_saved, 'ok'); })
          .catch(function () { toast(NL.CONFIG.strings.save_failed, 'error'); });
      });
    }
  }

  NL.currentData = null;
  NL.rerender = function () { render(); };

  function render() {
    if (!NL.currentData) {
      return;
    }
    var container = document.getElementById('netlens-canvas');
    if (!container) {
      return;
    }
    syncChipStyles();
    syncGroupButton();
    NL.physical.render(container, NL.currentData, NL.state);
  }

  var loadSeq = 0;

  function load() {
    var container = document.getElementById('netlens-canvas');
    if (!container) {
      return;
    }
    var seq = ++loadSeq;
    var url = urlParams();
    // `vlan` is the client-side chip selection, not a graph parameter.
    url.delete('vlan');
    url.delete('view');

    // Empty-scope rule (§4.2): no device-filter params -> nothing to draw.
    if (!hasScope(url)) {
      NL.currentData = null;
      showMessage(NL.CONFIG.strings.empty_scope, 'empty');
      return;
    }

    var params = {};
    url.forEach(function (value, key) {
      params[key] = params[key] === undefined ? value : [].concat(params[key], value);
    });
    showMessage(NL.CONFIG.strings.loading, 'loading');
    NL.fetchGraph(Object.assign({}, params, {count_only: '1'})).then(function (count) {
      if (seq !== loadSeq) {
        return null;
      }
      if (count.device_count > NL.CONFIG.warn_threshold) {
        if (!window.confirm(NL.CONFIG.strings.confirm_large.replace('{n}', count.device_count))) {
          NL.currentData = null;
          showMessage(NL.CONFIG.strings.cancelled, 'info');
          return null;
        }
      }
      return NL.fetchGraph(params);
    }).then(function (data) {
      if (!data || seq !== loadSeq) {
        return;
      }
      if (data.empty) {
        NL.currentData = null;
        showMessage(NL.CONFIG.strings.empty_scope, 'empty');
        return;
      }
      if (!(data.nodes || []).length) {
        NL.currentData = null;
        showMessage(NL.CONFIG.strings.no_results, 'empty');
        renderToolbar({vlans: [], findings: data.findings || []});
        return;
      }
      // Groups that no longer exist cannot stay expanded.
      var groupIds = new Set((data.groups || []).map(function (g) { return g.id; }));
      NL.state.expandedGroups.forEach(function (id) {
        if (!groupIds.has(id)) {
          NL.state.expandedGroups.delete(id);
        }
      });
      // A VLAN selection that does not exist in this drawing would dim
      // everything with no chip to clear it.
      if (NL.state.selectedVlan && !(data.vlans || []).some(function (v) {
        return chipKey(v) === NL.state.selectedVlan;
      })) {
        NL.state.selectedVlan = null;
        syncUrl();
      }
      NL.currentData = data;
      if (data.settings && typeof data.settings.save_positions === 'boolean') {
        NL.state.savePositions = data.settings.save_positions;
        var savePos = document.getElementById('netlens-save-positions');
        if (savePos) {
          savePos.checked = NL.state.savePositions;
        }
      }
      renderToolbar(data);
      // Box widths come from measured label text: measure with the real web
      // font, not a fallback that is still loading.
      return drawingFontsReady().then(function () {
        if (seq !== loadSeq) {
          return;
        }
        if (NL.clearMeasureCache) {
          NL.clearMeasureCache();
        }
        container.textContent = '';
        render();
      });
    }).catch(function (err) {
      if (seq === loadSeq) {
        NL.currentData = null;
        showMessage(NL.CONFIG.strings.error + ' ' + err.message, 'error');
      }
    });
  }

  // document.fonts.ready alone is not enough: a web font face (e.g. Inter
  // 500/600) is only fetched once something uses it, so the first drawing
  // would be measured with the fallback font and its labels would overflow
  // the boxes. Ask for every face the drawing uses before measuring.
  var fontsPromise = null;
  function drawingFontsReady() {
    if (!document.fonts || !document.fonts.load) {
      return Promise.resolve();
    }
    if (!fontsPromise) {
      var body = getComputedStyle(document.getElementById('netlens-canvas') || document.body).fontFamily ||
        'sans-serif';
      var mono = getComputedStyle(document.documentElement).getPropertyValue('--bs-font-monospace').trim() ||
        'monospace';
      var faces = ['400 13px ', '500 13px ', '600 14px '].map(function (f) { return f + body; });
      faces.push('400 11px ' + mono);
      fontsPromise = Promise.all(faces.map(function (f) {
        return document.fonts.load(f).catch(function () { return []; });
      })).then(function () { return document.fonts.ready; });
    }
    return fontsPromise;
  }

  // Make the canvas fill the rest of the viewport (never smaller than 360px).
  function sizeCanvas() {
    var canvas = document.getElementById('netlens-canvas');
    if (!canvas || !canvas.offsetParent) {
      return;
    }
    var top = canvas.getBoundingClientRect().top + window.scrollY;
    var footer = document.querySelector('footer.footer');
    var reserve = (footer ? footer.offsetHeight : 0) + 28;
    var h = Math.max(360, window.innerHeight - top - reserve);
    canvas.style.height = h + 'px';
    // Whatever sits below the canvas (legend, hint, page padding) differs
    // with the screen width: measure the real overflow and give it back, so
    // the page itself never needs a scrollbar.
    var over = document.documentElement.scrollHeight - window.innerHeight;
    if (over > 0) {
      canvas.style.height = Math.max(360, h - over - 4) + 'px';
    }
  }
  NL.sizeCanvas = sizeCanvas;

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
        sizeCanvas();
      } else {
        NL.popover.close();
      }
    },
    current: function () {
      var active = document.querySelector('#netlens-tabs [data-nl-tab].active');
      return active ? active.getAttribute('data-nl-tab') : 'filters';
    }
  };

  // Rebuild the URL from the filter form so the graph fetch sees the new
  // values without a page navigation:
  //  * FormData keeps every value of multi-selects (two sites, three roles…);
  //  * unchecked display options are sent as 0 — leaving them out would fall
  //    back to the user's/plugin defaults, so e.g. "Show end devices" could
  //    never be switched off;
  //  * device filters in the URL that are not form fields (e.g. `site` from a
  //    link) are preserved, so Apply never silently empties the scope.
  // NetBox 4.7 filter fields carry a lookup dropdown ("contains", "is
  // empty"...). Same rewrite as NetBox's filterModifiers.ts: `name` becomes
  // `name__ic`, or `name__empty=true`, according to the chosen modifier.
  function applyFilterModifiers(form, fd) {
    form.querySelectorAll('.filter-modifier-group').forEach(function (group) {
      var select = group.querySelector('.modifier-select');
      var wrapper = group.querySelector('.filter-value-container');
      var input = wrapper && wrapper.querySelector('input, select, textarea');
      if (!select || !input || !input.name) {
        return;
      }
      var name = input.name;
      var modifier = select.value;
      if (modifier === 'empty_true' || modifier === 'empty_false') {
        fd.delete(name);
        fd.set(name + '__empty', modifier === 'empty_true' ? 'true' : 'false');
        return;
      }
      var values = fd.getAll(name).filter(function (v) { return String(v).trim(); });
      fd.delete(name);
      var newName = !modifier || modifier === 'exact' ? name : name + '__' + modifier;
      values.forEach(function (v) {
        fd.append(newName, v);
      });
    });
  }

  function onFilterApply() {
    var form = document.getElementById('netlens-filter-form');
    var params = new URLSearchParams();
    if (form) {
      var formNames = {};
      form.querySelectorAll('[name]').forEach(function (field) {
        formNames[field.name] = true;
      });
      urlParams().forEach(function (value, key) {
        // `name__ic`, `name__empty`... belong to the form field `name`.
        var base = key.split('__')[0];
        if (!(key in formNames) && !(base in formNames) && key !== 'view' && key !== 'count_only') {
          params.append(key, value);
        }
      });
      var fd = new FormData(form);
      applyFilterModifiers(form, fd);
      fd.forEach(function (value, key) {
        if (key === 'csrfmiddlewaretoken' || value === '' || value instanceof File) {
          return;
        }
        params.append(key, value);
      });
      (NL.CONFIG.option_params || []).forEach(function (name) {
        var boxes = form.querySelectorAll('input[type="checkbox"][name="' + name + '"]');
        if (boxes.length === 1) {
          params.set(name, boxes[0].checked ? '1' : '0');
        }
      });
    }
    if (NL.state.selectedVlan) {
      params.set('vlan', NL.state.selectedVlan);
    }
    window.history.replaceState(null, '', window.location.pathname + '?' + params.toString());
    NL.NL_TABS.show('drawing');
    load();
  }

  document.addEventListener('DOMContentLoaded', function () {
    NL.CONFIG = JSON.parse(document.getElementById('netlens-config').textContent);
    NL.CONFIG.api = Object.assign({
      layouts: '/api/plugins/netlens/layouts/',
      preferences: '/api/plugins/netlens/preferences/'
    }, NL.CONFIG.api || {});
    NL.state.savePositions = !!NL.CONFIG.save_positions;
    // The django-debug-toolbar panel overlays the page in dev; hide it.
    var debugRoot = document.getElementById('djDebugRoot');
    if (debugRoot) {
      debugRoot.style.display = 'none';
    }
    var params = urlParams();
    NL.state.selectedVlan = params.get('vlan');

    document.querySelectorAll('#netlens-tabs [data-nl-tab]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        NL.NL_TABS.show(btn.getAttribute('data-nl-tab'));
      });
    });
    // Enter in a field or the Apply button: draw without a page reload.
    // Caught on the document in the capture phase so it runs before NetBox's
    // own filter-form handler, which would navigate to a URL built from the
    // form fields only, losing e.g. `site` from a link and unchecked options.
    document.addEventListener('submit', function (event) {
      if (event.target && event.target.id === 'netlens-filter-form') {
        event.preventDefault();
        event.stopImmediatePropagation();
        onFilterApply();
      }
    }, true);
    wireControls();
    window.addEventListener('resize', NL.debounce(sizeCanvas, 100));
    // The toolbar grows when the VLAN chips and buttons arrive (and wraps
    // on narrow screens): the canvas below must shrink with it, or the page
    // gets a scrollbar. Same for the legend below it (entries such as
    // "VPN tunnel" appear with the drawing and can wrap it to two lines).
    var toolbar = document.getElementById('netlens-toolbar');
    var legendEl = document.querySelector('.nl-legend');
    if (window.ResizeObserver) {
      var ro = new ResizeObserver(function () { sizeCanvas(); });
      [toolbar, legendEl].forEach(function (el) {
        if (el) {
          ro.observe(el);
        }
      });
    }
    // A link that already carries a scope opens straight on the drawing.
    NL.NL_TABS.show(hasScope(params) ? 'drawing' : 'filters');
    load();
  });
})(window.NetLens = window.NetLens || {});
