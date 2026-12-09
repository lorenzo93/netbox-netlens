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
  NL.dimsOf = NL.dimsOf || dimsOf;

  var BAR_H = 6;
  var BAR_GAP = 48;
  var BAR_Y0 = 140;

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

    layoutNodes(data, state);

    var bars = data.bars || [];
    var memberships = data.memberships || [];

    // Bars: horizontal rounded rects.
    var barSel = g.selectAll('g.bar')
      .data(bars, function (d) { return d.id; })
      .join('g')
      .attr('class', 'bar')
      .attr('transform', function (d, i) {
        return 'translate(0,' + (BAR_Y0 + i * BAR_GAP) + ')';
      });

    var barWidth = Math.max(800, (data.nodes || []).length * 100);
    var barRect = barSel.append('rect')
      .attr('x', 0)
      .attr('y', -BAR_H / 2)
      .attr('width', barWidth)
      .attr('height', BAR_H)
      .attr('rx', BAR_H / 2)
      .attr('fill', function (d) { return d.color; })
      .attr('fill-opacity', function (d) { return d.dashed ? 0.3 : 1; })
      .attr('stroke', function (d) { return d.dashed ? d.color : 'none'; })
      .attr('stroke-dasharray', function (d) { return d.dashed ? '4 3' : null; });

    // Bar warnings (§8.3): warning triangle + count at the left end of the bar.
    var warned = barSel.filter(function (d) { return (d.warnings || []).length; });
    warned.append('path')
      .attr('d', 'M 0,-8 L 12,-8 L 6,-18 Z')
      .attr('fill', 'var(--nl-warn)')
      .append('title')
      .text(function (d) {
        return (d.warnings || []).map(function (w) { return NL.CHECK_LABELS[w] || w; }).join(', ');
      });
    warned.append('text')
      .attr('x', 16)
      .attr('y', -6)
      .attr('class', 'nl-bar-warn-count')
      .text(function (d) { return (d.warnings || []).length; });

    barSel.append('text')
      .attr('x', barWidth + 10)
      .attr('y', 4)
      .attr('text-anchor', 'start')
      .attr('class', 'nl-bar-label')
      .text(function (d) { return d.label + (d.no_prefix ? ' (no prefix)' : ''); });

    // Memberships: vertical line from node to bar, dot at the bar.
    // Bars are re-sorted by the barycenter sweeps inside layoutNodes, so read
    // the final order from the DOM-independent order of `bars` here.
    var barY = {};
    bars.forEach(function (bar, i) {
      barY[bar.id] = BAR_Y0 + i * BAR_GAP;
    });
    var nodeY = {};
    (data.nodes || []).forEach(function (n) {
      nodeY[n.id] = n._y;
    });

    var nodeX = {};
    (data.nodes || []).forEach(function (n) {
      nodeX[n.id] = n._x;
    });
    var barById = {};
    bars.forEach(function (b) { barById[b.id] = b; });

    // Membership lines run from the node-box border to the bar, not from the
    // node center (the center is behind the icon).
    var nodeTier = {};
    (data.nodes || []).forEach(function (n) {
      nodeTier[n.id] = n.tier;
    });
    function memberY1(d) {
      var y = nodeY[d.node];
      if (y === undefined) {
        return 0;
      }
      var barCenter = barY[d.bar];
      if (barCenter === undefined) {
        return y;
      }
      // Node rows sit above or below the bars; connect at the box edge facing
      // the bars.
      var hh = (DIM_TIER[nodeTier[d.node]] || DIM_TIER[3]).h / 2;
      return barCenter > y ? y + hh : y - hh;
    }
    g.selectAll('line.nl-member')
      .data(memberships, function (d) { return d.id; })
      .join('line')
      .attr('class', 'nl-member')
      .attr('x1', function (d) { return nodeX[d.node] || 0; })
      .attr('y1', memberY1)
      .attr('x2', function (d) { return nodeX[d.node] || 0; })
      .attr('y2', function (d) { return barY[d.bar]; })
      .attr('stroke', 'var(--nl-line)')
      .attr('stroke-width', 1);

    g.selectAll('circle.nl-dot')
      .data(memberships, function (d) { return d.id; })
      .join('circle')
      .attr('class', 'nl-dot')
      .attr('cx', function (d) { return nodeX[d.node] || 0; })
      .attr('cy', function (d) { return barY[d.bar]; })
      .attr('r', 5)
      .attr('fill', function (d) {
        var bar = barById[d.bar];
        return d.dot === 'hollow' ? 'var(--nl-bg, #fff)' : (bar ? bar.color : '#94a3b8');
      })
      .attr('stroke', function (d) {
        var bar = barById[d.bar];
        return bar ? bar.color : '#94a3b8';
      });

    // Nodes.
    var nodeSel = g.selectAll('g.node')
      .data(data.nodes || [], function (d) { return d.id; })
      .join('g')
      .attr('class', function (d) { return 'node nl-node nl-kind-' + d.tier; })
      .attr('transform', function (d) {
        var dim = dimsOf(d);
        return 'translate(' + ((d._x || 0) - dim.w / 2) + ',' + ((d._y || 0) - dim.h / 2) + ')';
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

    nodeSel.append('text')
      .attr('x', function (d) { return 10 + dimsOf(d).icon + 8; })
      .attr('y', function (d) { return dimsOf(d).h / 2; })
      .attr('dominant-baseline', 'central')
      .attr('text-anchor', 'start')
      .attr('class', function (d) { return d.tier === 3 ? 'nl-node-sublabel' : 'nl-node-label'; })
      .text(function (d) { return d.label; });

    nodeSel.on('click', function (event, d) {
      event.stopPropagation();
      NL.popover.open(data.cards[d.card] || null, event);
    });
    barSel.on('click', function (event, d) {
      event.stopPropagation();
      NL.popover.open(data.cards[d.card] || null, event);
    });
    svg.on('click', function () {
      NL.popover.close();
    });

    NL.fitButton = function () {
      fitTo();
    };
    fitTo();
  }

  // Fit all content into the SVG viewport via the viewBox (§9.7 own layout).
  function fitTo() {
    var svgEl = document.querySelector('#netlens-canvas svg');
    if (!svgEl) {
      return;
    }
    // Fit the drawn content. The viewBox keeps the SVG's on-screen aspect so
    // the preserveAspectRatio meet-fit does not letterbox it: pad the content
    // box until its aspect matches the element's box.
    var pad = 40;
    var bb;
    try {
      bb = svgEl.getBBox();
    } catch (e) {
      bb = null;
    }
    if (!bb || !bb.width) {
      return;
    }
    var box = svgEl.getBoundingClientRect();
    if (!box.width || !box.height) {
      return;
    }
    var contentW = bb.width + pad * 2;
    var contentH = bb.height + pad * 2;
    var aspect = box.width / box.height;
    if (contentW / contentH < aspect) {
      contentW = contentH * aspect;
    } else {
      contentH = contentW / aspect;
    }
    var cx = bb.x + bb.width / 2;
    var cy = bb.y + bb.height / 2;
    svgEl.setAttribute('viewBox', (cx - contentW / 2) + ' ' + (cy - contentH / 2) + ' ' +
      contentW + ' ' + contentH);
  }

  // Own layout: rows by kind, barycenter sweeps (§9.7).
  function layoutNodes(data, state) {
    var nodes = data.nodes || [];
    var bars = data.bars || [];
    var barIndex = {};
    bars.forEach(function (bar, i) {
      barIndex[bar.id] = i;
    });

    // Order nodes by name first.
    var switches = nodes.filter(function (n) { return n.tier !== 3; })
      .sort(function (a, b) { return a.label.localeCompare(b.label); });
    var ends = nodes.filter(function (n) { return n.tier === 3; })
      .sort(function (a, b) { return a.label.localeCompare(b.label); });

    // Membership bar index per node (for barycenter).
    function nodeBarMean(node) {
      var mem = (data.memberships || []).filter(function (m) { return m.node === node.id; });
      if (!mem.length) {
        return bars.length;
      }
      var sum = 0;
      mem.forEach(function (m) {
        sum += barIndex[m.bar] || 0;
      });
      return sum / mem.length;
    }

    for (var sweep = 0; sweep < 4; sweep++) {
      switches.sort(function (a, b) { return nodeBarMean(a) - nodeBarMean(b); });
      ends.sort(function (a, b) { return nodeBarMean(a) - nodeBarMean(b); });
      // Order bars by mean x of their member nodes.
      var nodeX = {};
      switches.forEach(function (n, i) { nodeX[n.id] = i; });
      ends.forEach(function (n, i) { nodeX[n.id] = i + switches.length; });
      var barMean = {};
      (data.memberships || []).forEach(function (m) {
        var x = nodeX[m.node];
        if (x === undefined) {
          return;
        }
        barMean[m.bar] = (barMean[m.bar] || 0) + x;
      });
      var barCount = {};
      (data.memberships || []).forEach(function (m) {
        barCount[m.bar] = (barCount[m.bar] || 0) + 1;
      });
      bars.sort(function (a, b) {
        var ma = barMean[a.id] !== undefined ? barMean[a.id] / (barCount[a.id] || 1) : Infinity;
        var mb = barMean[b.id] !== undefined ? barMean[b.id] / (barCount[b.id] || 1) : Infinity;
        return ma - mb;
      });
      bars.forEach(function (bar, i) {
        barIndex[bar.id] = i;
      });
    }

    var lastBarY = BAR_Y0 + Math.max(0, bars.length - 1) * BAR_GAP;
    var endY = lastBarY + 140;
    var colWidth = 170;
    switches.forEach(function (n, i) {
      n._x = 80 + dimsOf(n).w / 2 + i * colWidth;
      n._y = 0;
    });
    ends.forEach(function (n, i) {
      n._x = 80 + dimsOf(n).w / 2 + i * colWidth;
      n._y = endY;
    });

    // Saved positions override.
    if (data.positions) {
      Object.keys(data.positions).forEach(function (id) {
        var node = nodes.find(function (n) { return n.id === id; });
        if (node && Array.isArray(data.positions[id])) {
          node._x = data.positions[id][0];
          node._y = data.positions[id][1];
        }
      });
    }
  }

  NL.logical = {render: render};
})(window.NetLens = window.NetLens || {});