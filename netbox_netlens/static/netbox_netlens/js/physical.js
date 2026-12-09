(function (NL) {
  'use strict';

  // Node boxes, styled after the prototype (rounded rect, label inside, icon
  // beside the label). Tier 0/1 are wide (purple/teal), tier 2 medium,
  // tier 3/end compact (gray).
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
        .style('opacity', function (d) {
          return d.unconnected ? 0.5 : 1;
        });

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
      var lineSel = g.selectAll('line.nl-line')
        .data(lines, function (d) { return d.id; })
        .join('line')
        .attr('class', 'nl-line')
        .each(function (d) { lineCoords(this, d); })
        .attr('stroke', function (d) {
          if (d.planned) {
            return 'var(--nl-planned)';
          }
          return 'var(--nl-line)';
        })
        .attr('stroke-width', function (d) { return d.width || 1; })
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

      // Interface name labels along lines. They are positioned along the
      // visible (border-to-border) segment so they follow dragged nodes.
      var lineLabelSel = g.selectAll('text.nl-line-label')
        .data(lines.filter(function (l) { return l.source_label; }), function (d) { return d.id; })
        .join('text')
        .attr('class', 'nl-line-label')
        .attr('text-anchor', 'middle')
        .text(function (d) { return d.source_label; });
      if (lineLabelSel.size()) {
        lineLabelSel.each(function (d) {
          var p = pointOnLine(d, 0.25);
          d3.select(this).attr('x', p[0]).attr('y', p[1] - 4);
        });
      }

      // Drag nodes; on drag end optionally save positions.
      nodeSel.call(d3.drag()
        .on('drag', function (event, d) {
          var p = positions[d.id];
          p[0] += event.dx;
          p[1] += event.dy;
          var dim = dimsOf(d);
          d3.select(this).attr('transform',
            'translate(' + (p[0] - dim.w / 2) + ',' + (p[1] - dim.h / 2) + ')');
          lineSel.each(function (l) { lineCoords(this, l); });
          lineLabelSel.each(function (l) {
            var pt = pointOnLine(l, 0.25);
            d3.select(this).attr('x', pt[0]).attr('y', pt[1] - 4);
          });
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
      lineSel.on('click', function (event, d) {
        event.stopPropagation();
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