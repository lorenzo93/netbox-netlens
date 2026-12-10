(function (NL) {
  'use strict';

  function currentSvg() {
    var canvas = document.getElementById('netlens-canvas');
    return canvas ? canvas.querySelector('svg') : null;
  }

  function cloneForExport() {
    var svg = currentSvg();
    if (!svg) {
      return null;
    }
    var clone = svg.cloneNode(true);
    // Export the whole drawing whatever the current zoom/pan: measure the
    // zoom layer in its own (untransformed) coordinates and drop the transform.
    var srcLayer = svg.querySelector('.zoom-layer');
    var bbox = srcLayer ? srcLayer.getBBox() : svg.getBBox();
    var layer = clone.querySelector('.zoom-layer');
    if (layer) {
      layer.removeAttribute('transform');
    }
    var pad = 20;
    clone.setAttribute('viewBox', (bbox.x - pad) + ' ' + (bbox.y - pad) + ' ' +
                                  (bbox.width + 2 * pad) + ' ' + (bbox.height + 2 * pad));
    clone.setAttribute('width', bbox.width + 2 * pad);
    clone.setAttribute('height', bbox.height + 2 * pad);
    clone.setAttribute('xmlns', 'http://www.w3.org/2000/svg');
    // Inline computed styles so the file renders without our CSS (§9.9).
    var props = ['fill', 'stroke', 'stroke-width', 'stroke-dasharray', 'opacity',
                 'font-size', 'font-family', 'font-weight'];
    var originals = svg.querySelectorAll('*');
    var clones = clone.querySelectorAll('*');
    for (var i = 0; i < originals.length && i < clones.length; i++) {
      var computed = window.getComputedStyle(originals[i]);
      props.forEach(function (prop) {
        clones[i].style.setProperty(prop, computed.getPropertyValue(prop));
      });
    }
    // Invisible click targets and hover titles do not belong in a file.
    clone.querySelectorAll('.nl-line-hit, title').forEach(function (el) { el.remove(); });
    return clone;
  }

  function serialize(clone) {
    return new XMLSerializer().serializeToString(clone);
  }

  function exportSvg() {
    var clone = cloneForExport();
    if (!clone) {
      return;
    }
    var blob = new Blob([serialize(clone)], {type: 'image/svg+xml'});
    NL.download(blob, 'netlens-' + NL.state.view + '.svg');
  }

  function exportPng() {
    var clone = cloneForExport();
    if (!clone) {
      return;
    }
    var svgText = serialize(clone);
    var img = new Image();
    var width = clone.viewBox.baseVal.width || 1200;
    var height = clone.viewBox.baseVal.height || 800;
    img.onload = function () {
      var canvas = document.createElement('canvas');
      canvas.width = width * 2;
      canvas.height = height * 2;
      var ctx = canvas.getContext('2d');
      var dark = document.documentElement.getAttribute('data-bs-theme') === 'dark';
      ctx.fillStyle = dark ? '#1b1f24' : '#ffffff';
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
      canvas.toBlob(function (blob) {
        NL.download(blob, 'netlens-' + NL.state.view + '.png');
      }, 'image/png');
    };
    img.src = 'data:image/svg+xml;base64,' + btoa(unescape(encodeURIComponent(svgText)));
  }

  function exportPdf() {
    var clone = cloneForExport();
    if (!clone) {
      return;
    }
    var width = clone.viewBox.baseVal.width || 1200;
    var height = clone.viewBox.baseVal.height || 800;
    var doc = new window.jspdf.jsPDF({
      orientation: width > height ? 'l' : 'p',
      unit: 'pt',
      format: [width, height]
    });
    doc.svg(clone, {x: 0, y: 0, width: width, height: height}).then(function () {
      doc.save('netlens-' + NL.state.view + '.pdf');
    });
  }

  NL.exportSvg = exportSvg;
  NL.exportPng = exportPng;
  NL.exportPdf = exportPdf;
})(window.NetLens = window.NetLens || {});