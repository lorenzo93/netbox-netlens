(function (NL) {
  'use strict';

  // The single visualization (prototype "Physical" view): node boxes, cable
  // links, interface pills, warning badges and VLAN-chip highlight/dim all on
  // one canvas. Node boxes: rounded rect, label inside, icon beside the label.
  // Tier 0/1 are wide (purple/teal), tier 2 medium, tier 3/end compact (gray).
  var DIM_TIER = [
    {w: 150, h: 48, icon: 24},
    {w: 130, h: 48, icon: 24},
    {w: 110, h: 40, icon: 20},
    {w: 84, h: 40, icon: 20}
  ];

  function dimsOf(node) {
    return DIM_TIER[node.tier] || DIM_TIER[3];
  }
  NL.dimsOf = dimsOf;

  function partitionOf(node) {
    if (node.kind === 'patchpanel') {
      return 3;
    }
    if (node.tier === 3) {
      return 4;
    }
    return node.tier;
  }

  // "vlan:<pk>" -> VID number, or null. The chip state uses 'vlan:<vid>',
  // line/node VLAN lists use 'vlan:<pk>'; the pk->vid map resolves both.
  function pkToVid(data) {
    var map = {};
    (data.vlans || []).forEach(function (v) {
      var pk = String(v.id || '').split(':')[1];
      if (pk) {
        map['vlan:' + pk] = v.vid;
      }
    });
    return map;
  }

  function render(container, data, state) {
    container.textContent = '';
    var svg = d3.select(container).append('svg')
      .attr('width', '100%')
      .attr('height', '100%')
      .attr('viewBox', '0 0 1200 800')
      .attr('preserveAspectRatio', 'xMidYMid meet')
      .style('display', 'block');

    var g = svg.append('g').attr('class', 'zoom-layer');
    svg.call(d3.zoom()
      .scaleExtent([0.1, 4])
      .on('zoom', function (event) {
        g.attr('transform', event.transform);
      }));

    var nodes = visibleNodes(data, state);
    var lines = visibleLines(data, state);
    var nodeById = {};
    nodes.forEach(function (n) { nodeById[n.id] = n; });

    // --- ELK layout ---------------------------------------------------------
    var layout = {
      id: 'root',
      layoutOptions: {
        'elk.algorithm': 'layered',
        'elk.direction': 'DOWN',
        'elk.partitioning.activate': 'true',
        'elk.layered.spacing.nodeNodeBetweenLayers': '90',
        'elk.spacing.nodeNode': '80',
        'elk.layered.crossingMinimization.strategy': 'LAYER_SWEEP',
        'elk.edgeRouting': 'POLYLINE'
      },
      children: nodes.map(function (n) {
        var dim = dimsOf(n);
        return {
          id: n.id,
          width: dim.w,
          height: dim.h,
          layoutOptions: {'elk.partitioning.partition': String(partitionOf(n))}
        };
      }),
      edges: lines.map(function (l) {
        return {id: l.id, sources: [l.source], targets: [l.target]};
      })
    };

    // VLAN-chip highlight/dim state (prototype rPhys semantics). Defined
    // BEFORE the ELK callback so the d3 accessors below can use it: d3 calls
    // .style('opacity', nodeOpacity) synchronously during the join, and a
    // `var` declared later in the same function would still be undefined
    // (hoisting) at that moment.
    var selectedVid = null;
    if (state.selectedVlan) {
      var vidMatch = String(state.selectedVlan).match(/^vlan:(\d+)$/);
      if (vidMatch) {
        selectedVid = parseInt(vidMatch[1], 10);
      }
    }
    var pkToVidMap = pkToVid(data);
    function carries(line) {
      if (selectedVid === null) {
        return true;
      }
      return (line.vlans || []).some(function (v) {
        return pkToVidMap[v] === selectedVid;
      });
    }
    function lineStroke(d) {
      if (selectedVid !== null && carries(d)) {
        var vlan = (data.vlans || []).find(function (v) { return v.vid === selectedVid; });
        if (vlan) {
          return vlan.color;
        }
      }
      if (d.planned) {
        return 'var(--nl-planned)';
      }
      return 'var(--nl-line)';
    }
    function lineWidth(d) {
      if (selectedVid !== null && carries(d)) {
        return Math.max(3, d.width || 1);
      }
      return d.width || 1;
    }
    function lineOpacity(d) {
      if (selectedVid !== null && !carries(d)) {
        return 0.15;
      }
      return 1;
    }
    function nodeOpacity(d) {
      if (selectedVid !== null) {
        var carried = (d.vlans || []).some(function (v) {
          return pkToVidMap[v] === selectedVid;
        });
        if (!carried) {
          return 0.25;
        }
        return d.unconnected ? 0.5 : 1;
      }
      return d.unconnected ? 0.5 : 1;
    }

    var elk = new ELK();
    elk.layout(layout).then(function (result) {
      var positions = {};
      (result.children || []).forEach(function (child) {
        positions[child.id] = [child.x + child.width / 2, child.y + child.height / 2];
      });

      // Saved positions override ELK positions.
      if (data.positions) {
        Object.keys(data.positions).forEach(function (id) {
          if (positions[id] && Array.isArray(data.positions[id])) {
            positions[id] = [data.positions[id][0], data.positions[id][1]];
          }
        });
      }

      var nodeSel = g.selectAll('g.node')
        .data(nodes, function (d) { return d.id; })
        .join('g')
        .attr('class', function (d) { return 'node nl-node nl-kind-' + d.tier; })
        .attr('transform', function (d) {
          var p = positions[d.id] || [0, 0];
          return 'translate(' + (p[0] - dimsOf(d).w / 2) + ',' + (p[1] - dimsOf(d).h / 2) + ')';
        })
        .style('opacity', nodeOpacity);

      nodeSel.append('rect')
        .attr('width', function (d) { return dimsOf(d).w; })
        .attr('height', function (d) { return dimsOf(d).h; })
        .attr('rx', 8)
        .attr('stroke-width', 1)
        .attr('stroke-dasharray', function (d) { return d.planned ? '4 3' : null; });

      // The MDI icon sits inside the box, left of the label (prototype style).
      nodeSel.append('path')
        .attr('class', 'nl-node-icon')
        .attr('d', function (d) { return NL.iconPath(d.icon); })
        .attr('transform', function (d) {
          var dim = dimsOf(d);
          var scale = dim.icon / 24;
          return 'translate(10,' + ((dim.h - dim.icon) / 2) + ') scale(' + scale + ')';
        });

      // Label inside the box, right of the icon; optional IP sublabel below it.
      var nodeText = nodeSel.append('text')
        .attr('x', function (d) { return 10 + dimsOf(d).icon + 8; })
        .attr('y', function (d) { return dimsOf(d).h / 2; })
        .attr('dominant-baseline', 'central')
        .attr('text-anchor', 'start')
        .attr('class', function (d) { return d.tier === 3 ? 'nl-node-sublabel' : 'nl-node-label'; })
        .text(function (d) { return d.label; });

      // IP addresses under the label when the toggle is on (§9.6).
      if (state.showIps) {
        nodeText.append('tspan')
          .attr('x', function (d) { return 10 + dimsOf(d).icon + 8; })
          .attr('dy', function (d) { return dimsOf(d).h >= 44 ? -1 : 13; })
          .attr('class', 'nl-node-sublabel')
          .text(function (d) {
            if (state.selectedVlan && d.ip_by_vlan && d.ip_by_vlan[state.selectedVlan]) {
              return d.ip_by_vlan[state.selectedVlan];
            }
            return d.primary_ip || '';
          });
      }

      // Lines run between the node-box borders (not the centers).
      function lineEnds(d) {
        var a = positions[d.source], b = positions[d.target];
        var na = nodeById[d.source], nb = nodeById[d.target];
        if (!a || !b || !na || !nb) {
          return null;
        }
        return {
          p1: borderPoint(a, b, dimsOf(na)),
          p2: borderPoint(b, a, dimsOf(nb))
        };
      }
      function lineCoords(el, d) {
        var e = lineEnds(d);
        if (!e) {
          return;
        }
        el.setAttribute('x1', e.p1[0]);
        el.setAttribute('y1', e.p1[1]);
        el.setAttribute('x2', e.p2[0]);
        el.setAttribute('y2', e.p2[1]);
      }
      // Point at fraction t along the visible (border-to-border) line segment.
      function pointOnLine(d, t) {
        var e = lineEnds(d);
        if (!e) {
          return [0, 0];
        }
        return [e.p1[0] + t * (e.p2[0] - e.p1[0]),
                e.p1[1] + t * (e.p2[1] - e.p1[1])];
      }

      // The VLAN-chip highlight/dim helpers (selectedVid, pkToVidMap,
      // carries, lineStroke, lineWidth, lineOpacity, nodeOpacity) are defined
      // above the ELK call — d3 invokes the accessors synchronously during
      // the joins below, so they must already be initialized.

      var lineSel = g.selectAll('line.nl-line')
        .data(lines, function (d) { return d.id; })
        .join('line')
        .attr('class', 'nl-line')
        .each(function (d) { lineCoords(this, d); })
        .attr('stroke', lineStroke)
        .attr('stroke-width', lineWidth)
        .attr('opacity', lineOpacity)
        .attr('stroke-dasharray', function (d) {
          if (d.planned) {
            return '6 4';
          }
          if (d.kind === 'circuit') {
            return '8 4';
          }
          if (d.kind === 'wireless') {
            return '2 4';
          }
          return null;
        });

      // Wide transparent hit line per link (prototype: stroke-width 14).
      var hitSel = g.selectAll('line.nl-line-hit')
        .data(lines, function (d) { return d.id; })
        .join('line')
        .attr('class', 'nl-line-hit')
        .each(function (d) { lineCoords(this, d); })
        .attr('stroke', 'transparent')
        .attr('stroke-width', 14)
        .style('cursor', 'pointer')
        .on('click', function (event, d) {
          event.stopPropagation();
          NL.popover.open(data.cards[d.card] || null, event);
        });

      // Interface-name pills on top of the lines (prototype rPhys: one pill at
      // t=.5 for a collapsed LAG, two at t=.38/.62 for a plain link). Each pill
      // is a rounded rect sized to its text and follows dragged nodes.
      var pillData = [];
      lines.forEach(function (l) {
        if (!l.source_label) {
          return;
        }
        pillData.push({line: l, text: l.source_label, t: l.kind === 'lag' ? 0.5 : 0.38});
        if (l.kind !== 'lag' && l.target_label) {
          pillData.push({line: l, text: l.target_label, t: 0.62});
        }
      });
      var pillSel = g.selectAll('g.nl-pill')
        .data(pillData, function (d) { return d.line.id + ':' + d.t; })
        .join('g')
        .attr('class', 'nl-pill')
        .style('cursor', 'pointer')
        .on('click', function (event, d) {
          event.stopPropagation();
          NL.popover.open(data.cards[d.line.card] || null, event);
        });
      pillSel.append('rect')
        .attr('class', 'nl-pill-bg')
        .attr('height', 18)
        .attr('rx', 9);
      pillSel.append('text')
        .attr('class', 'nl-pill-text')
        .attr('text-anchor', 'middle')
        .attr('dominant-baseline', 'central')
        .text(function (d) { return d.text; });

      function placePills() {
        pillSel.each(function (d) {
          var p = pointOnLine(d.line, d.t);
          var text = d3.select(this).select('text');
          var len = text.node() ? text.node().getComputedTextLength() : 40;
          var w = len + 14;
          d3.select(this).select('rect')
            .attr('x', p[0] - w / 2)
            .attr('y', p[1] - 9)
            .attr('width', w);
          text.attr('x', p[0]).attr('y', p[1]);
        });
      }
      placePills();

      // Warning badge (prototype's amber "!" circle) at the midpoint of lines
      // that carry cable warnings.
      var badgeSel = g.selectAll('g.nl-warn-badge')
        .data(lines.filter(function (l) { return (l.warnings || []).length; }),
              function (d) { return d.id; })
        .join('g')
        .attr('class', 'nl-warn-badge')
        .style('cursor', 'pointer')
        .on('click', function (event, d) {
          event.stopPropagation();
          NL.popover.open(data.cards[d.card] || null, event);
        });
      badgeSel.append('circle')
        .attr('class', 'nl-warn-circle')
        .attr('r', 9);
      badgeSel.append('text')
        .attr('class', 'nl-warn-text')
        .attr('text-anchor', 'middle')
        .attr('dominant-baseline', 'central')
        .text('!');

      function placeBadges() {
        badgeSel.each(function (l) {
          var p = pointOnLine(l, 0.5);
          d3.select(this).select('circle').attr('cx', p[0] + 16).attr('cy', p[1]);
          d3.select(this).select('text').attr('x', p[0] + 16).attr('y', p[1]);
        });
      }
      placeBadges();

      function repositionOverlays() {
        lineSel.each(function (l) { lineCoords(this, l); });
        hitSel.each(function (l) { lineCoords(this, l); });
        placePills();
        placeBadges();
      }

      // Drag nodes; on drag end optionally save positions. Everything anchored
      // to a segment (lines, hit lines, pills, badges) follows the drag.
      nodeSel.call(d3.drag()
        .on('drag', function (event, d) {
          var p = positions[d.id];
          p[0] += event.dx;
          p[1] += event.dy;
          var dim = dimsOf(d);
          d3.select(this).attr('transform',
            'translate(' + (p[0] - dim.w / 2) + ',' + (p[1] - dim.h / 2) + ')');
          repositionOverlays();
        })
        .on('end', function () {
          if (state.savePositions) {
            NL.savePositionsDebounced(data.view, positions);
          }
        }));

      // Click node -> card; group nodes toggle expansion instead.
      nodeSel.on('click', function (event, d) {
        event.stopPropagation();
        if (d.kind === 'group') {
          if (state.expandedGroups.has(d.id)) {
            state.expandedGroups.delete(d.id);
          } else {
            state.expandedGroups.add(d.id);
          }
          NL.rerender();
          return;
        }
        NL.popover.open(data.cards[d.card] || null, event);
      });
      svg.on('click', function () {
        NL.popover.close();
      });

      NL.fitButton = function () {
        fitTo(extentOf(positions, nodeById));
      };
      fitTo(extentOf(positions, nodeById));
    }).catch(function (err) {
      container.textContent = NL.CONFIG.strings.error + ' ' + err;
    });
  }

  // Fit the content extent to the SVG viewport by setting the viewBox.
  function fitTo(extent) {
    var svgEl = document.querySelector('#netlens-canvas svg');
    if (!svgEl || !extent) {
      return;
    }
    var pad = 60;
    var w = Math.max(extent.w + pad * 2, 1);
    var h = Math.max(extent.h + pad * 2, 1);
    svgEl.setAttribute('viewBox', (extent.x - pad) + ' ' + (extent.y - pad) + ' ' + w + ' ' + h);
  }

  function extentOf(positions, nodeById) {
    var minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    Object.keys(positions).forEach(function (id) {
      var p = positions[id];
      var dim = (nodeById[id] && dimsOf(nodeById[id])) || DIM_TIER[3];
      if (p[0] - dim.w / 2 < minX) { minX = p[0] - dim.w / 2; }
      if (p[1] - dim.h / 2 < minY) { minY = p[1] - dim.h / 2; }
      if (p[0] + dim.w / 2 > maxX) { maxX = p[0] + dim.w / 2; }
      if (p[1] + dim.h / 2 > maxY) { maxY = p[1] + dim.h / 2; }
    });
    if (minX === Infinity) {
      return null;
    }
    return {x: minX, y: minY, w: maxX - minX, h: maxY - minY};
  }

  // Line endpoints on the node border, not the node center: the line must start
  // at the edge of the box, not underneath the icon.
  function borderPoint(pos, toward, dims) {
    if (!pos || !toward) {
      return pos || [0, 0];
    }
    var dx = toward[0] - pos[0];
    var dy = toward[1] - pos[1];
    var len = Math.sqrt(dx * dx + dy * dy);
    if (!len) {
      return pos;
    }
    var ux = dx / len, uy = dy / len;
    // Half-extents of the node box.
    var hw = dims.w / 2, hh = dims.h / 2;
    var tx = ux !== 0 ? hw / Math.abs(ux) : Infinity;
    var ty = uy !== 0 ? hh / Math.abs(uy) : Infinity;
    var t = Math.min(tx, ty);
    return [pos[0] + ux * t, pos[1] + uy * t];
  }

  function visibleNodes(data, state) {
    var collapsed = {};
    (data.groups || []).forEach(function (group) {
      if (!state.expandedGroups.has(group.id)) {
        collapsed[group.id] = true;
      }
    });
    var nodes = (data.nodes || []).filter(function (n) {
      return !(n.group && collapsed[n.group]);
    });
    // One node per collapsed group, connected to its parent switch.
    (data.groups || []).forEach(function (group) {
      if (!collapsed[group.id]) {
        return;
      }
      nodes.push({
        id: group.id,
        kind: 'group',
        label: group.label,
        icon: 'group',
        tier: 3,
        color: '#64748b',
        planned: false,
        unconnected: false,
        vlans: [],
        card: group.id
      });
    });
    return nodes;
  }

  function visibleLines(data, state) {
    var nodeIds = {};
    visibleNodes(data, state).forEach(function (n) {
      nodeIds[n.id] = true;
    });
    return (data.lines || []).filter(function (l) {
      return nodeIds[l.source] && nodeIds[l.target];
    });
  }

  NL.physical = {render: render};
})(window.NetLens = window.NetLens || {});