(function (NL) {
  'use strict';

  // The single visualization (prototype "Physical" view): node boxes, cable
  // links, interface pills, warning badges and VLAN-chip highlight/dim on one
  // canvas.
  //
  // Design (fixes "moved items jump back when the VLAN changes"):
  //  * Layout and drawing are separate. ELK runs ONCE per dataset; the result
  //    seeds `R.positions`, a store that survives every redraw. Dragging writes
  //    into it (and into `R.manual`, the user-placed subset that can be saved).
  //  * Every render() is a cheap synchronous redraw into the same <svg>, so the
  //    zoom/pan transform and all positions are kept across chip clicks,
  //    toggles and group expansion.
  //  * Nodes that become visible later (expanding a group) are placed next to
  //    where their group was instead of re-running ELK and reshuffling all.

  // Box geometry per tier: tier 0/1 wide (purple), 2 medium (teal), 3 compact.
  var TIER = [
    {minW: 140, h: 48, icon: 22, font: 14, weight: 600},
    {minW: 130, h: 48, icon: 22, font: 14, weight: 600},
    {minW: 110, h: 44, icon: 20, font: 13, weight: 500},
    {minW: 84, h: 38, icon: 18, font: 12, weight: 500}
  ];
  var PAD_X = 12, ICON_GAP = 8, MAX_TEXT = 230, PARALLEL_GAP = 16;

  function tierOf(node) {
    return TIER[node.tier] || TIER[3];
  }

  // --- text measurement -------------------------------------------------
  // An off-screen SVG <text> measures exactly what the drawing will render
  // (canvas measureText disagrees with SVG text by ~10% under NetBox's font
  // settings) and keeps working while the drawing tab is hidden.
  var measureEl = null, measureCache = {};
  // cls: the CSS class the text is drawn with, so its font family is used.
  function textWidth(text, size, weight, cls) {
    text = String(text || '');
    var key = size + '|' + (weight || 400) + '|' + (cls || '') + '|' + text;
    if (measureCache[key] !== undefined) {
      return measureCache[key];
    }
    if (!measureEl || !document.body.contains(measureEl)) {
      var ns = 'http://www.w3.org/2000/svg';
      var svg = document.createElementNS(ns, 'svg');
      svg.setAttribute('aria-hidden', 'true');
      svg.setAttribute('class', 'nl-measure');
      svg.style.cssText = 'position:absolute;left:-10000px;top:0;width:10px;height:10px;visibility:hidden;';
      measureEl = document.createElementNS(ns, 'text');
      svg.appendChild(measureEl);
      document.body.appendChild(svg);
    }
    measureEl.setAttribute('class', cls || '');
    measureEl.style.fontSize = size + 'px';
    measureEl.style.fontWeight = weight || 400;
    measureEl.textContent = text;
    var w = measureEl.getComputedTextLength();
    measureCache[key] = w;
    return w;
  }
  NL.clearMeasureCache = function () { measureCache = {}; };

  function fitText(text, size, weight, max) {
    text = String(text || '');
    if (textWidth(text, size, weight) <= max) {
      return text;
    }
    var lo = 0, hi = text.length;
    while (lo < hi) {
      var mid = Math.ceil((lo + hi) / 2);
      if (textWidth(text.slice(0, mid) + '…', size, weight) <= max) {
        lo = mid;
      } else {
        hi = mid - 1;
      }
    }
    return text.slice(0, lo) + '…';
  }

  function ipOf(node, state) {
    if (!state.showIps) {
      return '';
    }
    // With a VLAN chip selected: the device's address in that VLAN.
    var sel = state.selectedVlan && String(state.selectedVlan).match(/^vlan:(\d+)/);
    var ip = (sel && node.ip_by_vlan && node.ip_by_vlan['vlan:' + sel[1]]) ||
      node.ip || node.primary_ip || '';
    // More addresses than the one shown: say how many (the card lists all).
    if (ip && node.ip_count > 1) {
      ip += '  +' + (node.ip_count - 1);
    }
    return ip;
  }

  // Box size from the measured label (and IP line), never narrower than the
  // tier minimum: labels must stay inside their box.
  function sizeNode(node, state) {
    var t = tierOf(node);
    var label = fitText(node.label, t.font, t.weight, MAX_TEXT);
    var ip = ipOf(node, state);
    // Second line: the site, for a tunnel endpoint outside the drawing and for
    // a device whose name another site also uses. The IP goes below it.
    var detail = node.detail ? fitText(node.detail, 11, 400, MAX_TEXT) : '';
    var rows = (detail ? 1 : 0) + (ip ? 1 : 0);
    var textW = Math.max(textWidth(label, t.font, t.weight),
                         ip ? textWidth(ip, 11, 400, 'nl-node-sublabel') : 0,
                         detail ? textWidth(detail, 11, 400, 'nl-node-detail') : 0);
    var extra = node.kind === 'group' ? 18 : 0;
    return {
      w: Math.ceil(Math.max(t.minW, PAD_X + t.icon + ICON_GAP + textW + PAD_X + extra)),
      h: rows === 2 ? Math.max(t.h, 62) : (rows ? Math.max(t.h, 50) : t.h),
      icon: t.icon, font: t.font, weight: t.weight,
      label: label, ip: ip, detail: detail, rows: rows
    };
  }
  NL.dimsOf = function (node) {
    return sizeNode(node, NL.state || {});
  };

  // Rows top to bottom: tunnel endpoints outside the drawing (the far end
  // of a VPN), then the tiers, then the virtual machines under their hosts.
  function partitionOf(node) {
    if (node.kind === 'external') {
      return 0;
    }
    if (node.kind === 'vm' || node.vms) {
      return 6;
    }
    if (node.kind === 'patchpanel') {
      return 4;
    }
    return node.tier === 3 ? 5 : node.tier + 1;
  }

  // A VM is drawn when the VM switch is on, or when it ends a VPN tunnel
  // (it was a tunnel endpoint before VMs could be drawn at all).
  function tunnelEnds(data) {
    var ends = {};
    (data.lines || []).forEach(function (l) {
      if (l.kind === 'tunnel') {
        ends[l.source] = true;
        ends[l.target] = true;
      }
    });
    return ends;
  }

  // --- visible graph (collapsed groups become one node + one link) ----------
  // forLayout: keep the tunnels even when they are switched off, so turning
  // them on later finds their endpoints already placed. VMs are laid out
  // only when shown: the VM switch lays the drawing out again.
  function visibleGraph(data, state, forLayout) {
    var showVms = !!state.showVms;
    var vmKept = tunnelEnds(data);
    var collapsed = {};
    (data.groups || []).forEach(function (g) {
      if (g.vms && !showVms) {
        return;
      }
      if (!state.expandedGroups.has(g.id)) {
        collapsed[g.id] = g;
      }
    });
    var byId = {};
    (data.nodes || []).forEach(function (n) { byId[n.id] = n; });
    // Where a host is drawn: itself, or the collapsed group it sits in (its
    // VMs then hang under the group box).
    function shown(id) {
      var n = byId[id];
      return n && n.group && collapsed[n.group] ? n.group : id;
    }
    var nodes = (data.nodes || []).filter(function (n) {
      if (n.kind === 'vm' && !showVms && !vmKept[n.id]) {
        return false;
      }
      return !(n.group && collapsed[n.group]);
    });
    var lines = (data.lines || []).filter(function (l) {
      return showVms || l.kind !== 'vm';
    }).map(function (l) {
      if (l.kind === 'vm' && shown(l.source) !== l.source) {
        return Object.assign({}, l, {source: shown(l.source)});
      }
      return l;
    });
    Object.keys(collapsed).forEach(function (gid) {
      var g = collapsed[gid];
      var members = {};
      g.members.forEach(function (m) { members[m] = true; });
      var vlans = {}, untagged = {}, planned = true, width = 1;
      (data.lines || []).forEach(function (l) {
        if (l.kind !== 'vm' && (members[l.source] || members[l.target])) {
          (l.vlans || []).forEach(function (v) { vlans[v] = true; });
          (l.untagged_vlans || []).forEach(function (v) { untagged[v] = true; });
          planned = planned && !!l.planned;
          width = Math.max(width, l.width || 1);
        }
      });
      var nodeVlans = {};
      g.members.forEach(function (m) {
        ((byId[m] || {}).vlans || []).forEach(function (v) { nodeVlans[v] = true; });
      });
      var parent = g.vms ? shown(g.parent) : g.parent;
      nodes.push({
        id: g.id, kind: 'group', label: g.label, icon: g.vms ? 'vm' : 'group', tier: 3,
        planned: false, unconnected: false, vlans: Object.keys(nodeVlans),
        card: g.id, members: g.members, vms: !!g.vms, host: g.vms ? parent : undefined
      });
      lines.push({
        id: 'groupline:' + g.id, kind: g.vms ? 'vm' : 'group', source: parent, target: g.id,
        source_label: null, target_label: null, width: g.vms ? 1 : width, planned: g.vms ? false : planned,
        vlans: g.vms ? [] : Object.keys(vlans), untagged_vlans: g.vms ? [] : Object.keys(untagged),
        warnings: [], card: null
      });
    });
    if (!forLayout && state.showTunnels === false) {
      lines = lines.filter(function (l) { return l.kind !== 'tunnel'; });
      nodes = nodes.filter(function (n) { return n.kind !== 'external'; });
    }
    var visible = {};
    nodes.forEach(function (n) { visible[n.id] = true; });
    lines = lines.filter(function (l) { return visible[l.source] && visible[l.target]; });
    return {nodes: nodes, lines: lines};
  }

  // --- persistent renderer state ---------------------------------------------
  var R = {
    container: null, svg: null, layer: null, zoom: null,
    data: null, positions: {}, manual: {}, layoutPending: null,
    needFit: true, userZoomed: false, selected: null, current: null
  };

  function ensureSvg(container) {
    if (R.svg && R.container === container && container.contains(R.svg.node())) {
      return;
    }
    container.textContent = '';
    R.container = container;
    R.svg = d3.select(container).append('svg')
      .attr('class', 'nl-svg')
      .attr('width', '100%')
      .attr('height', '100%')
      .style('display', 'block');
    R.layer = R.svg.append('g').attr('class', 'zoom-layer');
    R.zoom = d3.zoom()
      .scaleExtent([0.05, 4])
      .on('zoom', function (event) {
        R.layer.attr('transform', event.transform);
        // Level of detail: interface pills are unreadable when zoomed far out.
        R.svg.classed('nl-lod-low', event.transform.k < 0.45);
        if (event.sourceEvent) {
          R.userZoomed = true;
        }
      });
    R.svg.call(R.zoom).on('dblclick.zoom', null);
    R.svg.on('click', function () {
      NL.popover.close();
    });
    if (window.ResizeObserver) {
      var lastW = 0, lastH = 0;
      new ResizeObserver(function () {
        var r = container.getBoundingClientRect();
        if (!r.width || !r.height || (r.width === lastW && r.height === lastH)) {
          return;
        }
        lastW = r.width;
        lastH = r.height;
        if (R.needFit || !R.userZoomed) {
          fit(false);
        }
      }).observe(container);
    }
  }

  // Run ELK on the visible graph. Resolves to {id: [cx, cy]}.
  //
  // Tiers become rows: the layered algorithm must put the two ends of every
  // edge in different layers, so a same-tier link (core-a <-> core-b, a
  // firewall next to the cores, two distribution switches cross-linked) would
  // stack that tier into a tall chain. ELK therefore sees a same-tier link
  // (cable or tunnel) only as two edges from a helper point in a layer of
  // its own above the row; the link itself is drawn afterwards (as an arc
  // when needed). Tunnels between rows are ordinary edges, so a device
  // reached only through a tunnel sits by its peer. ELK's order is then
  // improved on the lines as drawn (reorderRows) and ELK runs again with
  // that order fixed, to place the boxes.
  function elkLayout(graph, dims) {
    var part = {};
    graph.nodes.forEach(function (n) { part[n.id] = partitionOf(n); });
    // Union-find over same-tier links -> cluster id per node.
    var parent = {};
    function find(x) {
      while (parent[x] !== x) {
        parent[x] = parent[parent[x]];
        x = parent[x];
      }
      return x;
    }
    graph.nodes.forEach(function (n) { parent[n.id] = n.id; });
    var crossEdges = [];
    var helpers = [];
    graph.lines.forEach(function (l) {
      if (part[l.source] !== part[l.target]) {
        crossEdges.push(l);
        return;
      }
      if (l.kind !== 'tunnel') {
        parent[find(l.source)] = find(l.target);
      }
      // ELK orders a row only by the links to other rows. A link within a
      // row goes through a helper point in a layer of its own just above
      // the row, so the crossing minimization pulls its two ends together.
      var h = 'nl-helper:' + l.id;
      helpers.push(h);
      crossEdges.push({id: h + ':a', source: h, target: l.source, helper: true});
      crossEdges.push({id: h + ':b', source: h, target: l.target, helper: true});
      part[h] = part[l.source] - 0.5;
    });
    var ordered = graph.nodes.slice().sort(function (a, b) {
      var ka = [part[a.id], find(a.id), a.id], kb = [part[b.id], find(b.id), b.id];
      for (var i = 0; i < 3; i++) {
        if (ka[i] < kb[i]) { return -1; }
        if (ka[i] > kb[i]) { return 1; }
      }
      return 0;
    });
    function elkGraph(nodes, withHelpers, forceOrder) {
      var options = {
        'elk.algorithm': 'layered',
        'elk.direction': 'DOWN',
        'elk.partitioning.activate': 'true',
        'elk.separateConnectedComponents': 'false',
        'elk.layered.spacing.nodeNodeBetweenLayers': '110',
        'elk.spacing.nodeNode': '44',
        'elk.layered.crossingMinimization.strategy': 'LAYER_SWEEP',
        'elk.layered.nodePlacement.strategy': 'BRANDES_KOEPF',
        'elk.layered.nodePlacement.bk.fixedAlignment': 'BALANCED',
        'elk.layered.considerModelOrder.strategy': 'NODES_AND_EDGES',
        'elk.edgeRouting': 'POLYLINE'
      };
      if (forceOrder) {
        options['elk.layered.crossingMinimization.forceNodeModelOrder'] = 'true';
      }
      // Partitions doubled (+2) so the helper layers get whole numbers too.
      var children = nodes.map(function (n) {
        return {
          id: n.id, width: dims[n.id].w, height: dims[n.id].h,
          layoutOptions: {'elk.partitioning.partition': String(part[n.id] * 2 + 2)}
        };
      });
      if (withHelpers) {
        children = children.concat(helpers.map(function (h) {
          return {id: h, width: 1, height: 1,
                  layoutOptions: {'elk.partitioning.partition': String(part[h] * 2 + 2)}};
        }));
      }
      return {
        id: 'root',
        layoutOptions: options,
        children: children,
        edges: crossEdges.filter(function (l) { return withHelpers || !l.helper; }).map(function (l) {
          return {id: l.id, sources: [l.source], targets: [l.target]};
        })
      };
    }
    // Rows top to bottom, each a list of node ids left to right.
    function rowsOf(result) {
      var rows = {};
      (result.children || []).forEach(function (c) {
        if (dims[c.id]) {
          (rows[part[c.id]] = rows[part[c.id]] || []).push(c);
        }
      });
      return Object.keys(rows).map(Number).sort(function (a, b) { return a - b; }).map(function (k) {
        var row = rows[k].sort(function (a, b) { return a.x - b.x; });
        var ids = row.map(function (c) { return c.id; });
        ids.slots = row.map(function (c) { return c.x + c.width / 2; });
        return ids;
      });
    }
    var byId = {};
    graph.nodes.forEach(function (n) { byId[n.id] = n; });
    var elk = new ELK();
    // ELK's own ordering, then fewer crossings of the lines as they are
    // drawn (tunnels and same-row arcs included), then ELK again with that
    // order fixed to place the boxes.
    return elk.layout(elkGraph(ordered, true, false)).then(function (first) {
      var rows = reorderRows(graph.lines, rowsOf(first), ORDER_BUDGET_MS);
      var nodes = [].concat.apply([], rows).map(function (id) { return byId[id]; });
      return elk.layout(elkGraph(nodes, false, true));
    }).then(function (result) {
      // Rows from top to bottom, 110 apart.
      var pos = {}, y = 0;
      rowsOf(result).forEach(function (ids) {
        var h = Math.max.apply(null, ids.map(function (id) { return dims[id].h; }));
        ids.forEach(function (id, i) { pos[id] = [ids.slots[i], y + h / 2]; });
        y += h + 110;
      });
      return pos;
    });
  }

  // --- row ordering ----------------------------------------------------------
  // Fewer crossings by moving each box to its best place in its row
  // ("sifting"), counted on a model of the drawing: rows evenly spread over
  // the same width, straight lines between rows, an arc over the boxes for a
  // link within a row. Only moves that remove crossings are kept, and the
  // search stops after `budget` ms so a large drawing still opens quickly.
  var ORDER_BUDGET_MS = 250;

  function reorderRows(allLines, rows, budget) {
    var rowOf = {}, idx = {};
    function reindex(k) {
      rows[k].forEach(function (id, i) { rowOf[id] = k; idx[id] = i; });
    }
    rows.forEach(function (r, k) { reindex(k); });
    var lines = allLines.filter(function (l) {
      return l.source !== l.target && rowOf[l.source] !== undefined && rowOf[l.target] !== undefined;
    });
    // Each row keeps the x positions ELK gave it; a move changes which box
    // takes which of them.
    var slots = rows.map(function (r) { return r.slots; });
    function at(id) {
      return [slots[rowOf[id]][idx[id]], rowOf[id] * 160];
    }
    function poly(l) {
      var a = at(l.source), b = at(l.target);
      if (rowOf[l.source] !== rowOf[l.target] || Math.abs(idx[l.source] - idx[l.target]) < 2) {
        return box([a, b]);
      }
      var lift = Math.min(160, 26 + Math.abs(b[0] - a[0]) * 0.18);
      var c = [(a[0] + b[0]) / 2, a[1] - 2 * lift], pts = [];
      for (var i = 0; i <= 6; i++) {
        var t = i / 6, u = 1 - t;
        pts.push([u * u * a[0] + 2 * u * t * c[0] + t * t * b[0], u * u * a[1] + 2 * u * t * c[1] + t * t * b[1]]);
      }
      return box(pts);
    }
    function turn(p, q, r) {
      return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0]);
    }
    function box(pts) {
      var b = [Infinity, Infinity, -Infinity, -Infinity];
      pts.forEach(function (q) {
        b[0] = Math.min(b[0], q[0]); b[1] = Math.min(b[1], q[1]);
        b[2] = Math.max(b[2], q[0]); b[3] = Math.max(b[3], q[1]);
      });
      pts.box = b;
      return pts;
    }
    function cross(p, q) {
      if (p.box[0] > q.box[2] || q.box[0] > p.box[2] || p.box[1] > q.box[3] || q.box[1] > p.box[3]) {
        return false;
      }
      for (var i = 0; i < p.length - 1; i++) {
        for (var j = 0; j < q.length - 1; j++) {
          if (turn(p[i], p[i + 1], q[j]) * turn(p[i], p[i + 1], q[j + 1]) < 0 &&
              turn(q[j], q[j + 1], p[i]) * turn(q[j], q[j + 1], p[i + 1]) < 0) {
            return true;
          }
        }
      }
      return false;
    }
    var polys = lines.map(poly);
    var byRow = rows.map(function () { return []; });
    lines.forEach(function (l, i) {
      byRow[rowOf[l.source]].push(i);
      if (rowOf[l.target] !== rowOf[l.source]) {
        byRow[rowOf[l.target]].push(i);
      }
    });
    // Crossings that involve a line ending in row k: the only ones a change
    // of order in row k can change.
    function cost(k) {
      var mine = byRow[k], isMine = {}, n = 0;
      mine.forEach(function (i) { isMine[i] = true; polys[i] = poly(lines[i]); });
      mine.forEach(function (i) {
        var a = lines[i];
        for (var j = 0; j < lines.length; j++) {
          if (j === i || (isMine[j] && j < i)) {
            continue;
          }
          var b = lines[j];
          if (a.source === b.source || a.source === b.target || a.target === b.source || a.target === b.target) {
            continue;
          }
          if (cross(polys[i], polys[j])) {
            n++;
          }
        }
      });
      return n;
    }
    var deadline = Date.now() + budget, improved = true;
    while (improved && Date.now() < deadline) {
      improved = false;
      for (var k = 0; k < rows.length; k++) {
        if (rows[k].length < 2 || !byRow[k].length) {
          continue;
        }
        var best = cost(k);
        rows[k].slice().forEach(function (id) {
          if (Date.now() >= deadline) {
            return;
          }
          var from = idx[id], bestAt = from;
          rows[k].splice(from, 1);
          for (var p = 0; p <= rows[k].length; p++) {
            if (p === from) {
              continue;
            }
            rows[k].splice(p, 0, id);
            reindex(k);
            var c = cost(k);
            if (c < best) {
              best = c;
              bestAt = p;
            }
            rows[k].splice(p, 1);
          }
          rows[k].splice(bestAt, 0, id);
          reindex(k);
          if (bestAt !== from) {
            improved = true;
          }
        });
        cost(k);
      }
    }
    return rows;
  }

  // Place nodes that have no position yet (revealed group members, a group
  // node being collapsed again) next to related nodes, without moving others.
  function placeMissing(data, graph, dims) {
    var groupsById = {};
    (data.groups || []).forEach(function (g) { groupsById[g.id] = g; });
    var pending = {};
    graph.nodes.forEach(function (n) {
      if (R.positions[n.id]) {
        return;
      }
      if (n.kind === 'group') {
        var pts = (n.members || []).map(function (m) { return R.positions[m]; }).filter(Boolean);
        if (pts.length) {
          R.positions[n.id] = [d3.mean(pts, function (p) { return p[0]; }),
                               d3.min(pts, function (p) { return p[1]; })];
          return;
        }
        var parent = R.positions[(groupsById[n.id] || {}).parent];
        R.positions[n.id] = parent ? [parent[0], parent[1] + 140] : [0, 0];
        return;
      }
      var key = n.group || 'loose';
      (pending[key] = pending[key] || []).push(n);
    });
    var placed = [];
    Object.keys(pending).forEach(function (key) {
      var members = pending[key];
      var anchor = R.positions[key];
      if (!anchor && groupsById[key]) {
        var p = R.positions[groupsById[key].parent];
        anchor = p ? [p[0], p[1] + 140] : null;
      }
      anchor = anchor || [0, 0];
      // A compact block (about twice as wide as tall), parked at the free
      // spot nearest the group: revealed members must not land on top of
      // the boxes already drawn (e.g. the next switch's end devices).
      var cols = Math.max(1, Math.min(members.length, Math.ceil(Math.sqrt(members.length * 2))));
      var rows = Math.ceil(members.length / cols);
      var cellW = d3.max(members, function (n) { return dims[n.id].w; }) + 16;
      var cellH = d3.max(members, function (n) { return dims[n.id].h; }) + 24;
      var blockW = cols * cellW, blockH = rows * cellH;
      var memberIds = {};
      members.forEach(function (n) { memberIds[n.id] = true; });
      var others = graph.nodes.filter(function (n) {
        return !memberIds[n.id] && n.id !== key && R.positions[n.id] && dims[n.id];
      }).map(function (n) {
        var q = R.positions[n.id], d = dims[n.id];
        return {x0: q[0] - d.w / 2, x1: q[0] + d.w / 2, y0: q[1] - d.h / 2, y1: q[1] + d.h / 2};
      });
      var top = anchor[1] - dims[members[0].id].h / 2;
      function free(cx, y) {
        var x0 = cx - blockW / 2 - 8, x1 = cx + blockW / 2 + 8, y0 = y - 8, y1 = y + blockH;
        return !others.some(function (o) { return o.x0 < x1 && x0 < o.x1 && o.y0 < y1 && y0 < o.y1; });
      }
      var best = null;
      for (var dy = 0; dy <= 12 && !best; dy++) {
        for (var dx = 0; dx <= 24; dx++) {
          var shifts = dx === 0 ? [0] : [-dx, dx];
          for (var k = 0; k < shifts.length; k++) {
            var cx = anchor[0] + shifts[k] * cellW / 2, y = top + dy * cellH;
            if (free(cx, y)) {
              var score = Math.abs(shifts[k]) * cellW / 2 + dy * cellH * 1.5;
              if (!best || score < best.score) {
                best = {cx: cx, y: y, score: score};
              }
            }
          }
        }
      }
      best = best || {cx: anchor[0], y: top};
      members.forEach(function (n, i) {
        var col = i % cols, row = Math.floor(i / cols);
        R.positions[n.id] = [best.cx + (col - (cols - 1) / 2) * cellW,
                             best.y + row * cellH + dims[n.id].h / 2];
        placed.push(n.id);
      });
    });
    return placed;
  }

  // Pan (same zoom) so freshly revealed boxes are on screen.
  function reveal(ids, dims) {
    if (!ids.length || R.needFit) {
      return;
    }
    var box = R.container.getBoundingClientRect();
    var t = d3.zoomTransform(R.svg.node());
    var x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    ids.forEach(function (id) {
      var q = R.positions[id], d = dims[id];
      x0 = Math.min(x0, q[0] - d.w / 2); x1 = Math.max(x1, q[0] + d.w / 2);
      y0 = Math.min(y0, q[1] - d.h / 2); y1 = Math.max(y1, q[1] + d.h / 2);
    });
    var sx0 = t.applyX(x0), sx1 = t.applyX(x1), sy0 = t.applyY(y0), sy1 = t.applyY(y1);
    var pad = 24, mx = 0, my = 0;
    // Bigger than the screen (phones): show its top-left corner.
    if (sx1 - sx0 > box.width - 2 * pad) {
      mx = pad - sx0;
    } else if (sx0 < pad) {
      mx = pad - sx0;
    } else if (sx1 > box.width - pad) {
      mx = box.width - pad - sx1;
    }
    if (sy1 - sy0 > box.height - 2 * pad) {
      my = pad - sy0;
    } else if (sy0 < pad) {
      my = pad - sy0;
    } else if (sy1 > box.height - pad) {
      my = box.height - pad - sy1;
    }
    if (mx || my) {
      // Expanding a group can resize the toolbar and so the canvas: the
      // resize must not re-fit the whole drawing over this pan.
      R.userZoomed = true;
      R.svg.transition().duration(300).call(R.zoom.transform, t.translate(mx / t.k, my / t.k));
    }
  }

  // --- geometry --------------------------------------------------------------
  // Where the ray from the box center `pos` toward `toward` leaves the box.
  function borderPoint(pos, toward, dim) {
    var dx = toward[0] - pos[0], dy = toward[1] - pos[1];
    var len = Math.sqrt(dx * dx + dy * dy);
    if (!len) {
      return [pos[0], pos[1]];
    }
    var ux = dx / len, uy = dy / len;
    var tx = ux !== 0 ? (dim.w / 2) / Math.abs(ux) : Infinity;
    var ty = uy !== 0 ? (dim.h / 2) / Math.abs(uy) : Infinity;
    var t = Math.min(tx, ty);
    return [pos[0] + ux * t, pos[1] + uy * t];
  }

  // Parallel links between the same two nodes fan out as gentle curves.
  function assignOffsets(lines) {
    var pairs = {};
    lines.forEach(function (l) {
      var key = l.source < l.target ? l.source + '|' + l.target : l.target + '|' + l.source;
      (pairs[key] = pairs[key] || []).push(l);
    });
    var offsets = {};
    Object.keys(pairs).forEach(function (key) {
      var group = pairs[key];
      group.forEach(function (l, i) {
        offsets[l.id] = (i - (group.length - 1) / 2) * PARALLEL_GAP;
      });
    });
    return offsets;
  }

  function lineGeometry(l, dims, offsets) {
    var a = R.positions[l.source], b = R.positions[l.target];
    if (!a || !b) {
      return null;
    }
    var off = offsets[l.id] || 0;
    // Two nodes on the same row with other boxes in between: arc over them
    // instead of drawing straight through the boxes.
    if (Math.abs(a[1] - b[1]) < 2 && rowBlocked(l, a, b, dims)) {
      var dxr = Math.abs(b[0] - a[0]);
      var lift = Math.min(160, 26 + dxr * 0.18) + Math.abs(off);
      var cTop = [(a[0] + b[0]) / 2, Math.min(a[1], b[1]) - 2 * lift];
      return {p1: borderPoint(a, cTop, dims[l.source]), p2: borderPoint(b, cTop, dims[l.target]), c: cTop};
    }
    if (!off) {
      var p1 = borderPoint(a, b, dims[l.source]);
      var p2 = borderPoint(b, a, dims[l.target]);
      return {p1: p1, p2: p2, c: null};
    }
    // Perpendicular from the canonical (sorted) direction so every link of a
    // pair bends to its own side whatever its source/target order.
    var s = l.source < l.target ? a : b, t = l.source < l.target ? b : a;
    var dx = t[0] - s[0], dy = t[1] - s[1];
    var len = Math.sqrt(dx * dx + dy * dy) || 1;
    var nx = -dy / len, ny = dx / len;
    var c = [(a[0] + b[0]) / 2 + nx * off * 2, (a[1] + b[1]) / 2 + ny * off * 2];
    return {p1: borderPoint(a, c, dims[l.source]), p2: borderPoint(b, c, dims[l.target]), c: c};
  }

  function rowBlocked(l, a, b, dims) {
    var lo = Math.min(a[0], b[0]), hi = Math.max(a[0], b[0]);
    var ids = Object.keys(dims);
    for (var i = 0; i < ids.length; i++) {
      var id = ids[i];
      if (id === l.source || id === l.target) {
        continue;
      }
      var p = R.positions[id];
      if (p && p[0] > lo && p[0] < hi && Math.abs(p[1] - a[1]) < dims[id].h / 2 + 2) {
        return true;
      }
    }
    return false;
  }

  function pointAt(g, t) {
    if (!g.c) {
      return [g.p1[0] + t * (g.p2[0] - g.p1[0]), g.p1[1] + t * (g.p2[1] - g.p1[1])];
    }
    var u = 1 - t;
    return [u * u * g.p1[0] + 2 * u * t * g.c[0] + t * t * g.p2[0],
            u * u * g.p1[1] + 2 * u * t * g.c[1] + t * t * g.p2[1]];
  }

  function pathOf(g) {
    if (!g) {
      return '';
    }
    if (!g.c) {
      return 'M' + g.p1[0] + ',' + g.p1[1] + 'L' + g.p2[0] + ',' + g.p2[1];
    }
    return 'M' + g.p1[0] + ',' + g.p1[1] + 'Q' + g.c[0] + ',' + g.c[1] + ' ' + g.p2[0] + ',' + g.p2[1];
  }

  // --- main entry ------------------------------------------------------------
  function render(container, data, state) {
    ensureSvg(container);
    if (R.data !== data) {
      // New dataset: lay it out once. Saved positions (server) and positions
      // the user dragged in this page override the computed layout.
      R.data = data;
      R.selected = null;
      R.needFit = true;
      var manual = {};
      Object.keys(data.positions || {}).forEach(function (id) {
        var p = data.positions[id];
        if (Array.isArray(p) && p.length === 2 && isFinite(p[0]) && isFinite(p[1])) {
          manual[id] = [p[0], p[1]];
        }
      });
      Object.keys(R.manual).forEach(function (id) { manual[id] = R.manual[id]; });
      R.manual = manual;
      R.positions = {};
      var graph = visibleGraph(data, state, true);
      var dims = {};
      graph.nodes.forEach(function (n) { dims[n.id] = sizeNode(n, state); });
      var pending = R.layoutPending = elkLayout(graph, dims).then(function (pos) {
        if (R.layoutPending !== pending || R.data !== data) {
          return;
        }
        R.layoutPending = null;
        R.positions = pos;
        Object.keys(R.manual).forEach(function (id) {
          R.positions[id] = R.manual[id].slice();
        });
        draw(data, NL.state);
      }).catch(function (err) {
        container.textContent = NL.CONFIG.strings.error + ' ' + err;
        R.svg = null;
      });
      return;
    }
    if (R.layoutPending) {
      return;  // the pending layout draws with the latest state when it lands
    }
    draw(data, state);
  }

  // Lay the drawing out again, keeping dragged/saved positions (the VM
  // switch adds or removes a whole row).
  function relayout() {
    var data = R.data;
    R.data = null;
    if (data && R.container) {
      render(R.container, data, NL.state);
    }
  }

  // Re-run the automatic layout, forgetting dragged/saved positions.
  function resetLayout() {
    R.manual = {};
    var data = R.data;
    R.data = null;
    if (data && R.container) {
      render(R.container, data, NL.state);
    }
  }

  function draw(data, state) {
    var graph = visibleGraph(data, state);
    var dims = {};
    var nodeById = {};
    graph.nodes.forEach(function (n) {
      dims[n.id] = sizeNode(n, state);
      nodeById[n.id] = n;
    });
    placeMissing(data, graph, dims);
    // Boxes that just appeared (an expanded group), whether freshly placed
    // or put back where they were saved/dragged: bring them on screen.
    var prevVisible = R.visible;
    R.visible = new Set(graph.nodes.map(function (n) { return n.id; }));
    var revealed = prevVisible ? graph.nodes.filter(function (n) {
      return !prevVisible.has(n.id);
    }).map(function (n) { return n.id; }) : [];
    var offsets = assignOffsets(graph.lines);
    R.current = {graph: graph, dims: dims, nodeById: nodeById, offsets: offsets};

    // VLAN-chip highlight/dim (prototype rPhys). Chips use 'vlan:<vid>',
    // lines and nodes carry 'vlan:<pk>'; map pk -> vid to compare.
    // The selected chip is one VLAN (its 'vlan:<pk>' id): two sites' VLAN 10
    // are different VLANs and light up separately.
    var selectedVid = null, selectedId = null, vlanColor = null;
    (data.vlans || []).forEach(function (v) {
      if (state.selectedVlan && NL.chipKey(v) === state.selectedVlan) {
        selectedVid = v.vid;
        selectedId = v.id;
        vlanColor = v.color;
      }
    });
    function hasVid(list) {
      return (list || []).indexOf(selectedId) !== -1;
    }
    function carries(l) {
      return selectedVid === null || hasVid(l.vlans);
    }
    function lineStroke(l) {
      if (selectedVid !== null && carries(l) && vlanColor) {
        return vlanColor;
      }
      if (l.kind === 'tunnel') {
        return 'var(--nl-tunnel)';
      }
      if (l.planned) {
        return 'var(--nl-planned)';
      }
      return l.kind === 'lag' ? 'var(--nl-lag)' : 'var(--nl-line)';
    }
    var legend = document.querySelector('.nl-legend');
    if (legend) {
      legend.classList.toggle('nl-has-tunnels', (data.lines || []).some(function (l) { return l.kind === 'tunnel'; }));
      legend.classList.toggle('nl-tunnels-on', state.showTunnels !== false);
      legend.classList.toggle('nl-vms-on', graph.lines.some(function (l) { return l.kind === 'vm'; }));
      legend.classList.toggle('nl-vlan-on', selectedVid !== null && !!vlanColor);
      legend.style.setProperty('--nl-legend-vlan', vlanColor || '');
    }
    // Highlighted VLAN: solid where it travels untagged (access / native),
    // hollow "pipe" where it rides tagged inside a trunk.
    function hollow(l) {
      return selectedVid !== null && carries(l) &&
        (l.untagged_vlans || []).indexOf(selectedId) === -1;
    }
    function lineWidth(l) {
      var w = l.width || 1;
      if (selectedVid !== null && carries(l)) {
        w = Math.max(hollow(l) ? 6 : 3, w);
      }
      if (R.selected && R.selected === l.card) {
        w += 2;
      }
      return w;
    }
    function lineOpacity(l) {
      if (selectedVid !== null && !carries(l)) {
        return 0.15;
      }
      return l.disabled ? 0.45 : 1;
    }
    // A device is in the VLAN if it carries it, or sits at the end of a
    // link that carries it (a server's NIC usually has no VLAN mode: the
    // VLAN is set on the switch port).
    var onVlanLink = {};
    if (selectedVid !== null) {
      graph.lines.forEach(function (l) {
        if (hasVid(l.vlans)) {
          onVlanLink[l.source] = true;
          onVlanLink[l.target] = true;
        }
      });
    }
    function nodeOpacity(n) {
      if (selectedVid !== null && !hasVid(n.vlans) && !onVlanLink[n.id]) {
        return 0.25;
      }
      return n.unconnected ? 0.6 : 1;
    }

    var layer = R.layer;
    layer.selectAll('*').remove();
    var linesG = layer.append('g').attr('class', 'nl-lines');
    var nodesG = layer.append('g').attr('class', 'nl-nodes');
    var overG = layer.append('g').attr('class', 'nl-overlays');

    function geo(l) {
      return lineGeometry(l, dims, offsets);
    }

    // Tunnels: a faint wide halo under the thin line, like a tube.
    var glowSel = linesG.selectAll('path.nl-tunnel-glow')
      .data(graph.lines.filter(function (l) { return l.kind === 'tunnel'; }), function (l) { return l.id; })
      .join('path')
      .attr('class', 'nl-tunnel-glow')
      .attr('data-id', function (l) { return l.id; })
      .attr('fill', 'none')
      .attr('d', function (l) { return pathOf(geo(l)); })
      .attr('stroke', 'var(--nl-tunnel)')
      .attr('stroke-width', function (l) { return R.selected && R.selected === l.card ? 14 : 10; })
      .attr('stroke-linecap', 'round')
      .attr('opacity', function (l) { return lineOpacity(l) * 0.2; })
      .style('pointer-events', 'none');

    // Links: visible path + wide transparent hit path (prototype: 14px).
    var lineSel = linesG.selectAll('path.nl-line')
      .data(graph.lines, function (l) { return l.id; })
      .join('path')
      .attr('class', function (l) { return 'nl-line nl-line-' + l.kind; })
      .attr('data-id', function (l) { return l.id; })
      .attr('fill', 'none')
      .attr('d', function (l) { return pathOf(geo(l)); })
      .attr('stroke', lineStroke)
      .attr('stroke-width', lineWidth)
      .attr('stroke-linecap', 'round')
      .attr('opacity', lineOpacity)
      .attr('stroke-dasharray', function (l) {
        if (l.kind === 'tunnel') {
          return l.planned ? '6 4' : null;  // dashes mean "planned", as for cables
        }
        if (l.planned) {
          return '6 4';
        }
        if (l.kind === 'circuit') {
          return '8 4';
        }
        if (l.kind === 'wireless') {
          return '2 4';
        }
        if (l.kind === 'vm') {
          return '3 3';  // "runs on", not a cable
        }
        return null;
      });

    // The hollow centre: canvas colour drawn over the middle of the line,
    // leaving two thin rails in the VLAN colour.
    var coreSel = linesG.selectAll('path.nl-line-core')
      .data(graph.lines.filter(hollow), function (l) { return l.id; })
      .join('path')
      .attr('class', 'nl-line-core')
      .attr('data-id', function (l) { return l.id; })
      .attr('fill', 'none')
      .attr('d', function (l) { return pathOf(geo(l)); })
      .attr('stroke', 'var(--nl-canvas-bg)')
      .attr('stroke-width', function (l) { return lineWidth(l) - 3; })
      .attr('stroke-linecap', 'round')
      .attr('stroke-dasharray', function (l) { return l.planned ? '6 4' : null; })
      .style('pointer-events', 'none');

    var hitSel = linesG.selectAll('path.nl-line-hit')
      .data(graph.lines.filter(function (l) { return l.card; }), function (l) { return l.id; })
      .join('path')
      .attr('class', 'nl-line-hit')
      .attr('data-id', function (l) { return l.id; })
      .attr('fill', 'none')
      .attr('stroke', 'transparent')
      .attr('stroke-width', 14)
      .attr('d', function (l) { return pathOf(geo(l)); })
      .on('click', function (event, l) {
        event.stopPropagation();
        openCard(l.card, event);
      });

    // Nodes.
    var nodeSel = nodesG.selectAll('g.node')
      .data(graph.nodes, function (n) { return n.id; })
      .join('g')
      .attr('class', function (n) {
        return 'node nl-node nl-kind-' + (n.tier in TIER ? n.tier : 3) +
               (n.kind === 'group' ? ' nl-group' : '') +
               (n.kind === 'external' ? ' nl-external' : '') +
               (n.kind === 'vm' || n.vms ? ' nl-vm' : '') +
               (R.selected && R.selected === n.card ? ' nl-selected' : '');
      })
      .attr('data-id', function (n) { return n.id; })
      .attr('transform', function (n) { return nodeTransform(n, dims); })
      .style('opacity', nodeOpacity);

    nodeSel.append('title').text(function (n) {
      return n.kind === 'group' ? n.label + ' — ' + (NL.CONFIG.strings.expand_group || 'click to expand')
                                : n.label;
    });
    nodeSel.append('rect')
      .attr('width', function (n) { return dims[n.id].w; })
      .attr('height', function (n) { return dims[n.id].h; })
      .attr('rx', 8)
      .attr('stroke-dasharray', function (n) {
        return n.planned ? '4 3' : (n.kind === 'group' || n.kind === 'external' ? '6 3' : null);
      });
    nodeSel.append('path')
      .attr('class', 'nl-node-icon')
      .attr('d', function (n) { return NL.iconPath(n.icon); })
      .attr('transform', function (n) {
        var d = dims[n.id];
        return 'translate(' + PAD_X + ',' + ((d.h - d.icon) / 2) + ') scale(' + (d.icon / 24) + ')';
      });
    nodeSel.append('text')
      .attr('class', 'nl-node-label')
      .attr('x', function (n) { return PAD_X + dims[n.id].icon + ICON_GAP; })
      .attr('y', function (n) { var d = dims[n.id]; return d.h / 2 - [0, 8, 14][d.rows]; })
      .attr('dominant-baseline', 'central')
      .style('font-size', function (n) { return dims[n.id].font + 'px'; })
      .style('font-weight', function (n) { return dims[n.id].weight; })
      .text(function (n) { return dims[n.id].label; });
    nodeSel.filter(function (n) { return dims[n.id].detail; })
      .append('text')
      .attr('class', 'nl-node-detail')
      .attr('x', function (n) { return PAD_X + dims[n.id].icon + ICON_GAP; })
      .attr('y', function (n) { return dims[n.id].h / 2 + (dims[n.id].rows === 2 ? 2 : 9); })
      .attr('dominant-baseline', 'central')
      .text(function (n) { return dims[n.id].detail; });
    nodeSel.filter(function (n) { return dims[n.id].ip; })
      .append('text')
      .attr('class', 'nl-node-sublabel')
      .attr('x', function (n) { return PAD_X + dims[n.id].icon + ICON_GAP; })
      .attr('y', function (n) { return dims[n.id].h / 2 + (dims[n.id].rows === 2 ? 16 : 9); })
      .attr('dominant-baseline', 'central')
      .text(function (n) { return dims[n.id].ip; });
    nodeSel.filter(function (n) { return n.kind === 'group'; })
      .append('text')
      .attr('class', 'nl-group-plus')
      .attr('x', function (n) { return dims[n.id].w - 14; })
      .attr('y', function (n) { return dims[n.id].h / 2; })
      .attr('text-anchor', 'middle')
      .attr('dominant-baseline', 'central')
      .text('+');

    // Interface pills: A-side label near A, B-side label near B; a LAG whose
    // two ends share a name gets one pill in the middle (prototype).
    // A tunnel gets one pill in its middle: its name, and the protocol on a
    // second line (the card lists the tunnel interfaces), whatever the
    // interface-name switch says.
    var pillData = [];
    graph.lines.forEach(function (l) {
      if (l.kind === 'tunnel' && l.label) {
        pillData.push({line: l, text: l.label, sub: l.protocol || '', end: 'mid', tunnel: true});
      }
    });
    if (state.showIfNames) {
      graph.lines.forEach(function (l) {
        if (l.kind === 'tunnel') {
          return;
        }
        if (!l.source_label && !l.target_label) {
          return;
        }
        if (l.kind === 'lag' && l.source_label === l.target_label) {
          pillData.push({line: l, text: l.source_label, end: 'mid'});
          return;
        }
        if (l.source_label) {
          pillData.push({line: l, text: l.source_label, end: 'a'});
        }
        if (l.target_label) {
          pillData.push({line: l, text: l.target_label, end: 'b'});
        }
        // Fallback for links too short for two pills: one "A · B" pill.
        if (l.source_label && l.target_label) {
          pillData.push({line: l, text: NL.shortIfName(l.source_label) + ' · ' + NL.shortIfName(l.target_label),
                         end: 'ab'});
        }
      });
    }
    pillData.forEach(function (p) {
      p.text = p.tunnel ? fitText(p.text, 11, 400, 200)
        : fitText(p.end === 'ab' ? p.text : NL.shortIfName(p.text), 11, 400, p.end === 'ab' ? 180 : 110);
      p.sub = p.sub ? fitText(p.sub, 10, 400, 200) : '';
      p.w = Math.ceil(Math.max(textWidth(p.text, 11, p.tunnel ? 500 : 400), p.sub ? textWidth(p.sub, 10, 400) : 0)) + 14;
      p.h = p.sub ? 30 : 18;
    });
    var pillsByLine = {};
    pillData.forEach(function (p) {
      (pillsByLine[p.line.id] = pillsByLine[p.line.id] || {})[p.end] = p;
    });
    pillData.sort(function (x, y) {
      var rx = x.end === 'mid' || x.end === 'ab' ? 0 : 1, ry = y.end === 'mid' || y.end === 'ab' ? 0 : 1;
      return rx - ry;
    });
    var pillSel = overG.selectAll('g.nl-pill')
      .data(pillData, function (p) { return p.line.id + ':' + p.end; })
      .join('g')
      .attr('class', function (p) { return p.tunnel ? 'nl-pill nl-pill-tunnel' : 'nl-pill'; })
      .style('opacity', function (p) { return lineOpacity(p.line) < 1 ? 0.25 : 1; })
      .on('click', function (event, p) {
        event.stopPropagation();
        openCard(p.line.card, event);
      });
    pillSel.append('rect').attr('class', 'nl-pill-bg').attr('height', function (p) { return p.h; })
      .attr('rx', 9)
      .attr('width', function (p) { return p.w; });
    pillSel.append('text').attr('class', 'nl-pill-text')
      .attr('text-anchor', 'middle').attr('dominant-baseline', 'central')
      .attr('y', function (p) { return p.sub ? -6 : 0; })
      .text(function (p) { return p.text; });
    pillSel.filter(function (p) { return p.sub; })
      .append('text').attr('class', 'nl-pill-sub')
      .attr('text-anchor', 'middle').attr('dominant-baseline', 'central')
      .attr('y', 7)
      .text(function (p) { return p.sub; });

    // Warning badge (prototype's amber "!") in the middle of a link.
    var badgeSel = overG.selectAll('g.nl-warn-badge')
      .data(graph.lines.filter(function (l) { return (l.warnings || []).length; }),
            function (l) { return l.id; })
      .join('g')
      .attr('class', 'nl-warn-badge')
      .style('opacity', function (l) { return lineOpacity(l) < 1 ? 0.25 : 1; })
      .on('click', function (event, l) {
        event.stopPropagation();
        openCard(l.card, event);
      });
    badgeSel.append('title').text(function (l) {
      return (l.warnings || []).map(function (w) { return NL.CHECK_LABELS[w] || w; }).join(', ');
    });
    badgeSel.append('circle').attr('class', 'nl-warn-circle').attr('r', 8);
    badgeSel.append('text').attr('class', 'nl-warn-text')
      .attr('text-anchor', 'middle').attr('dominant-baseline', 'central').text('!');

    // Pill placement: each label sits next to its own end of the link and
    // slides along the link until it no longer overlaps another pill or a
    // node box. A link too short for two pills shows one combined pill, or
    // none when even that does not fit (the card still has the names).
    function alongExtent(g, w) {
      var dx = g.p2[0] - g.p1[0], dy = g.p2[1] - g.p1[1];
      var len = Math.sqrt(dx * dx + dy * dy) || 1;
      return {len: len, along: Math.abs(dx / len) * w / 2 + Math.abs(dy / len) * 9};
    }
    function overlaps(r, rects) {
      for (var i = 0; i < rects.length; i++) {
        var o = rects[i];
        if (r.x < o.x + o.w && r.x + r.w > o.x && r.y < o.y + o.h && r.y + r.h > o.y) {
          return true;
        }
      }
      return false;
    }
    function placeOverlays() {
      var obstacles = [];
      graph.nodes.forEach(function (n) {
        var p = R.positions[n.id], d = dims[n.id];
        if (p) {
          obstacles.push({x: p[0] - d.w / 2 - 2, y: p[1] - d.h / 2 - 2, w: d.w + 4, h: d.h + 4});
        }
      });
      var mids = {};
      var placement = {};
      // Decide per link which pills show.
      Object.keys(pillsByLine).forEach(function (lid) {
        var ps = pillsByLine[lid];
        var g = geo(ps.a ? ps.a.line : (ps.mid || ps.b || ps.ab).line);
        if (!g) {
          return;
        }
        if (ps.mid) {
          placement[lid + ':mid'] = {g: g, t: 0.5};
          return;
        }
        var ea = ps.a ? alongExtent(g, ps.a.w) : null;
        var eb = ps.b ? alongExtent(g, ps.b.w) : null;
        var len = (ea || eb).len;
        if (ea && eb && len < ea.along + eb.along + 34) {
          var eab = alongExtent(g, ps.ab.w);
          if (len > 2 * eab.along + 12) {
            placement[lid + ':ab'] = {g: g, t: 0.5};
          }
          return;
        }
        if (ea) {
          placement[lid + ':a'] = {g: g, ext: ea, fromEnd: false};
        }
        if (eb) {
          placement[lid + ':b'] = {g: g, ext: eb, fromEnd: true};
        }
      });
      var placed = [];
      pillSel.each(function (p) {
        var key = p.line.id + ':' + p.end;
        var pl = placement[key];
        var el = d3.select(this);
        if (!pl) {
          el.style('display', 'none');
          return;
        }
        el.style('display', null);
        var pt, rect;
        if (pl.t !== undefined && p.tunnel) {
          // Several tunnels leave the same hub: slide each name along its
          // line until it clears the others and the boxes.
          var steps = [0.5, 0.42, 0.58, 0.34, 0.66, 0.26, 0.74, 0.2, 0.8];
          pt = null;
          for (var si = 0; si < steps.length && !pt; si++) {
            var c = pointAt(pl.g, steps[si]);
            var rr = {x: c[0] - p.w / 2 - 1, y: c[1] - p.h / 2 - 1, w: p.w + 2, h: p.h + 2};
            if (!overlaps(rr, placed) && !overlaps(rr, obstacles)) {
              pt = c;
            }
          }
          if (!pt) {
            // No free spot: on a link shorter than its name (two boxes side
            // by side) the pill would cover a box; the card still names it.
            var gl = Math.hypot(pl.g.p2[0] - pl.g.p1[0], pl.g.p2[1] - pl.g.p1[1]);
            if (gl < p.w + 24) {
              el.style('display', 'none');
              return;
            }
            pt = pointAt(pl.g, 0.5);
          }
          mids[p.line.id] = p.w;
        } else if (pl.t !== undefined) {
          pt = pointAt(pl.g, pl.t);
          mids[p.line.id] = p.w;
        } else {
          var base = 10 + pl.ext.along, max = pl.ext.len / 2 - 4;
          var best = null;
          for (var d = base; d <= Math.max(base, max); d += 12) {
            var t = Math.min(0.5, d / pl.ext.len);
            var cand = pointAt(pl.g, pl.fromEnd ? 1 - t : t);
            var r = {x: cand[0] - p.w / 2 - 1, y: cand[1] - 10, w: p.w + 2, h: 20};
            if (!best) {
              best = cand;
            }
            if (!overlaps(r, placed) && !overlaps(r, obstacles)) {
              best = cand;
              break;
            }
          }
          pt = best;
        }
        rect = {x: pt[0] - p.w / 2 - 1, y: pt[1] - p.h / 2 - 1, w: p.w + 2, h: p.h + 2};
        placed.push(rect);
        el.attr('transform', 'translate(' + pt[0] + ',' + pt[1] + ')');
        el.select('rect').attr('x', -p.w / 2).attr('y', -p.h / 2);
      });
      badgeSel.each(function (l) {
        var g = geo(l);
        if (!g) {
          return;
        }
        var pt = pointAt(g, 0.5);
        var shift = mids[l.id] ? mids[l.id] / 2 + 10 : 0;
        d3.select(this).attr('transform', 'translate(' + (pt[0] + shift) + ',' + pt[1] + ')');
      });
    }
    placeOverlays();

    function updateLinks(touching) {
      lineSel.filter(touching).attr('d', function (l) { return pathOf(geo(l)); });
      glowSel.filter(touching).attr('d', function (l) { return pathOf(geo(l)); });
      coreSel.filter(touching).attr('d', function (l) { return pathOf(geo(l)); });
      hitSel.filter(touching).attr('d', function (l) { return pathOf(geo(l)); });
      placeOverlays();
    }

    // Drag: the position store is updated, so nothing ever snaps back.
    nodeSel.call(d3.drag()
      .container(function () { return layer.node(); })
      .clickDistance(4)
      .on('drag', function (event, n) {
        // Raise on the first movement, not on 'start' (= mousedown): moving
        // the element in the DOM between mousedown and mouseup makes the
        // browser drop the click, so cards would never open.
        if (!this.classList.contains('nl-dragging')) {
          d3.select(this).raise().classed('nl-dragging', true);
        }
        var p = R.positions[n.id];
        p[0] += event.dx;
        p[1] += event.dy;
        R.manual[n.id] = [p[0], p[1]];
        d3.select(this).attr('transform', nodeTransform(n, dims));
        updateLinks(function (l) { return l.source === n.id || l.target === n.id; });
      })
      .on('end', function () {
        d3.select(this).classed('nl-dragging', false);
        if (state.savePositions) {
          NL.savePositionsDebounced(data.view || 'physical', R.manual);
        }
      }));

    function activate(event, n) {
      if (n.kind === 'group') {
        NL.popover.close();
        state.expandedGroups.add(n.id);
        NL.rerender();
        return;
      }
      openCard(n.card, event);
    }
    nodeSel.on('click', function (event, n) {
      event.stopPropagation();
      activate(event, n);
    });
    // Keyboard: Tab moves between devices, Enter/Space opens the card.
    nodeSel
      .attr('tabindex', 0)
      .attr('role', 'button')
      .attr('aria-label', function (n) { return n.label; })
      .on('keydown', function (event, n) {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          var r = this.getBoundingClientRect();
          activate({clientX: r.right, clientY: r.top}, n);
          // The redraw replaced the element: keep keyboard focus on it.
          var again = R.layer.select('g.node[data-id="' + CSS.escape(n.id) + '"]').node();
          if (again) {
            again.focus({preventScroll: true});
          }
        }
      });

    // Hover: emphasize the node's links.
    nodeSel.on('mouseenter', function (event, n) {
      if (selectedVid !== null) {
        return;  // keep the VLAN colors readable
      }
      lineSel.classed('nl-emph', function (l) { return l.source === n.id || l.target === n.id; });
    }).on('mouseleave', function () {
      lineSel.classed('nl-emph', false);
    });

    if (R.needFit) {
      fit(false);
    } else {
      reveal(revealed, dims);
    }
  }

  function nodeTransform(n, dims) {
    var p = R.positions[n.id] || [0, 0];
    return 'translate(' + (p[0] - dims[n.id].w / 2) + ',' + (p[1] - dims[n.id].h / 2) + ')';
  }

  function openCard(cardId, event) {
    var card = cardId && R.data && R.data.cards ? R.data.cards[cardId] : null;
    if (!card) {
      return;
    }
    R.selected = cardId;
    NL.rerender();
    NL.popover.open(card, event, function () {
      if (R.selected) {
        R.selected = null;
        NL.rerender();
      }
    });
  }

  // --- zoom helpers ------------------------------------------------------------
  function extent() {
    if (!R.current) {
      return null;
    }
    var minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    R.current.graph.nodes.forEach(function (n) {
      var p = R.positions[n.id], d = R.current.dims[n.id];
      if (!p || !d) {
        return;
      }
      minX = Math.min(minX, p[0] - d.w / 2);
      minY = Math.min(minY, p[1] - d.h / 2);
      maxX = Math.max(maxX, p[0] + d.w / 2);
      maxY = Math.max(maxY, p[1] + d.h / 2);
    });
    if (minX === Infinity) {
      return null;
    }
    // Links can reach outside the boxes (arcs over a row): include them.
    try {
      var bb = R.layer.select('.nl-lines').node().getBBox();
      if (bb.width || bb.height) {
        minX = Math.min(minX, bb.x);
        minY = Math.min(minY, bb.y);
        maxX = Math.max(maxX, bb.x + bb.width);
        maxY = Math.max(maxY, bb.y + bb.height);
      }
    } catch (e) { /* not rendered yet */ }
    return {x: minX, y: minY, w: maxX - minX, h: maxY - minY};
  }

  // Fit the whole drawing into the canvas. Small drawings are not blown up
  // beyond 1.25x (text stays at its designed size); huge ones shrink.
  function fit(animate, full) {
    if (!R.svg) {
      return;
    }
    var box = R.svg.node().getBoundingClientRect();
    var ext = extent();
    if (!box.width || !box.height || !ext) {
      R.needFit = true;  // hidden tab: fit when it becomes visible
      return;
    }
    R.needFit = false;
    R.userZoomed = false;
    var pad = box.width < 600 ? 16 : 40;
    var k = Math.min((box.width - 2 * pad) / Math.max(ext.w, 1),
                     (box.height - 2 * pad) / Math.max(ext.h, 1), 1.25);
    k = Math.max(k, 0.05);
    var tx = box.width / 2 - (ext.x + ext.w / 2) * k;
    var ty = box.height / 2 - (ext.y + ext.h / 2) * k;
    // On a phone or tablet, a whole wide network shrinks to unreadable text. The
    // automatic fit keeps text legible and shows the top (core) of the
    // drawing; the Fit button (full=true) still shows everything.
    var minK = box.width < 600 ? 0.5 : (box.width < 1000 ? 0.6 : 0);
    if (!full && k < minK) {
      k = minK;
      tx = box.width / 2 - (ext.x + ext.w / 2) * k;
      ty = ext.h * k + 2 * pad <= box.height ? box.height / 2 - (ext.y + ext.h / 2) * k : pad - ext.y * k;
    }
    var t = d3.zoomIdentity.translate(tx, ty).scale(k);
    (animate ? R.svg.transition().duration(300) : R.svg).call(R.zoom.transform, t);
  }

  function zoomBy(factor) {
    if (R.svg) {
      R.userZoomed = true;
      R.svg.transition().duration(200).call(R.zoom.scaleBy, factor);
    }
  }

  // Center on a node or link and open its card (used by the findings list).
  function focus(objectId) {
    if (!R.data || !R.current) {
      return false;
    }
    var data = R.data;
    // A device hidden inside a collapsed group: expand the group first.
    var node = (data.nodes || []).find(function (n) { return n.id === objectId; });
    if (node && node.group && !NL.state.expandedGroups.has(node.group)) {
      NL.state.expandedGroups.add(node.group);
      NL.rerender();
    }
    var target = null, cardId = null;
    if (R.positions[objectId] && R.current.nodeById[objectId]) {
      target = R.positions[objectId];
      cardId = R.current.nodeById[objectId].card;
    } else {
      var line = R.current.graph.lines.find(function (l) {
        return l.id === objectId || l.card === objectId;
      });
      if (line) {
        var g = lineGeometry(line, R.current.dims, R.current.offsets);
        target = g ? pointAt(g, 0.5) : null;
        cardId = line.card;
      }
    }
    if (!target) {
      return false;
    }
    var box = R.svg.node().getBoundingClientRect();
    var k = Math.max(d3.zoomTransform(R.svg.node()).k, 0.9);
    var t = d3.zoomIdentity.translate(box.width / 2 - target[0] * k, box.height / 2 - target[1] * k).scale(k);
    R.userZoomed = true;
    R.svg.transition().duration(350).call(R.zoom.transform, t);
    R.selected = cardId;
    NL.rerender();
    var card = cardId && data.cards ? data.cards[cardId] : null;
    if (card) {
      var r = R.svg.node().getBoundingClientRect();
      NL.popover.open(card, {clientX: r.left + box.width / 2 + 20, clientY: r.top + box.height / 2 + 20},
        function () { R.selected = null; NL.rerender(); });
    }
    return true;
  }

  NL.fitButton = function () { fit(true, true); };
  NL.physical = {
    render: render,
    resetLayout: resetLayout,
    relayout: relayout,
    fit: fit,
    zoomBy: zoomBy,
    focus: focus,
    manualPositions: function () { return R.manual; },
    clearSelection: function () { R.selected = null; },
    // test/debug helpers
    _positions: function () { return R.positions; },
    _geometry: {borderPoint: borderPoint, pointAt: pointAt}
  };
})(window.NetLens = window.NetLens || {});
