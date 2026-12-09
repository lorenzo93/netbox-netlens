(function (NL) {
  'use strict';

  var NODE_W = 44;
  var NODE_H = 60;
  var BAR_H = 6;
  var BAR_GAP = 48;
  var BAR_Y0 = 140;
  var COL_W = 90;

  function render(container, data, state) {
    container.textContent = '';
    var svg = d3.select(container).append('svg')
      .attr('width', '100%')
      .attr('height', '100%')
      .attr('viewBox', '0 0 1200 800')
      .attr('preserveAspectRatio', 'xMidYMid meet');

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

    barSel.append('rect')
      .attr('x', 0)
      .attr('y', -BAR_H / 2)
      .attr('width', Math.max(800, (data.nodes || []).length * COL_W))
      .attr('height', BAR_H)
      .attr('rx', BAR_H / 2)
      .attr('fill', function (d) { return d.color; })
      .attr('fill-opacity', function (d) { return d.dashed ? 0.3 : 1; })
      .attr('stroke', function (d) { return d.dashed ? d.color : 'none'; })
      .attr('stroke-dasharray', function (d) { return d.dashed ? '4 3' : null; });

    barSel.append('text')
      .attr('x', -8)
      .attr('y', 4)
      .attr('text-anchor', 'end')
      .attr('class', 'nl-bar-label')
      .text(function (d) { return d.label; });

    // Memberships: vertical line from node to bar, dot at the bar.
    var barY = {};
    bars.forEach(function (bar, i) {
      barY[bar.id] = BAR_Y0 + i * BAR_GAP;
    });
    var nodeY = {};
    (data.nodes || []).forEach(function (n) {
      nodeY[n.id] = n._y;
    });

    g.selectAll('line.nl-member')
      .data(memberships, function (d) { return d.id; })
      .join('line')
      .attr('class', 'nl-member')
      .attr('x1', function (d) { return (nodeY[d.node] || 0) + NODE_W / 2; })
      .attr('y1', function (d) { return nodeY[d.node] || 0; })
      .attr('x2', function (d) { return (nodeY[d.node] || 0) + NODE_W / 2; })
      .attr('y2', function (d) { return barY[d.bar]; })
      .attr('stroke', 'var(--nl-line)')
      .attr('stroke-width', 1);

    g.selectAll('circle.nl-dot')
      .data(memberships, function (d) { return d.id; })
      .join('circle')
      .attr('class', 'nl-dot')
      .attr('cx', function (d) { return (nodeY[d.node] || 0) + NODE_W / 2; })
      .attr('cy', function (d) { return barY[d.bar]; })
      .attr('r', 5)
      .attr('fill', function (d) {
        var bar = bars.find(function (b) { return b.id === d.bar; });
        return bar ? bar.color : '#94a3b8';
      })
      .attr('fill', function (d) {
        return d.dot === 'hollow' ? 'var(--nl-bg, #fff)' : (bars.find(function (b) { return b.id === d.bar; }) || {}).color;
      })
      .attr('stroke', function (d) {
        var bar = bars.find(function (b) { return b.id === d.bar; });
        return bar ? bar.color : '#94a3b8';
      });

    // Nodes.
    var nodeSel = g.selectAll('g.node')
      .data(data.nodes || [], function (d) { return d.id; })
      .join('g')
      .attr('class', 'node')
      .attr('transform', function (d) {
        return 'translate(' + ((d._x || 0) - NODE_W / 2) + ',' + ((d._y || 0) - NODE_H / 2) + ')';
      })
      .style('opacity', function (d) {
        return d.unconnected ? 0.5 : 1;
      });

    nodeSel.append('rect')
      .attr('width', NODE_W)
      .attr('height', NODE_W)
      .attr('rx', 8)
      .attr('fill', function (d) { return d.color; })
      .attr('fill-opacity', 0.15)
      .attr('stroke', function (d) { return d.color; })
      .attr('stroke-width', 1.5)
      .attr('stroke-dasharray', function (d) { return d.planned ? '4 3' : null; });

    nodeSel.append('path')
      .attr('d', function (d) { return NL.iconPath(d.icon); })
      .attr('transform', 'translate(10,10)')
      .attr('fill', function (d) { return d.color; });

    nodeSel.append('text')
      .attr('x', NODE_W / 2)
      .attr('y', NODE_W + 14)
      .attr('text-anchor', 'middle')
      .attr('class', 'nl-node-label')
      .text(function (d) { return d.label; });

    nodeSel.on('click', function (event, d) {
      event.stopPropagation();
      NL.cards.open(data.cards[d.card] || null);
    });
    barSel.on('click', function (event, d) {
      event.stopPropagation();
      NL.cards.open(data.cards[d.card] || null);
    });
    svg.on('click', function () {
      var instance = bootstrap.Offcanvas.getInstance(document.getElementById('netlens-card'));
      if (instance) {
        instance.hide();
      }
    });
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
    switches.forEach(function (n, i) {
      n._x = 80 + i * COL_W;
      n._y = 0;
    });
    ends.forEach(function (n, i) {
      n._x = 80 + i * COL_W;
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