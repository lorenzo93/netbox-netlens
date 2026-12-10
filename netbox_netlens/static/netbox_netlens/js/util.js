(function (NL) {
  'use strict';

  NL.escape = function (value) {
    if (value === null || value === undefined) {
      return '';
    }
    return String(value);
  };

  NL.el = function (tag, attrs, children) {
    var node = document.createElement(tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (key) {
        if (key === 'class') {
          node.className = attrs[key];
        } else if (key === 'text') {
          node.textContent = attrs[key];
        } else if (key.startsWith('on') && typeof attrs[key] === 'function') {
          node.addEventListener(key.slice(2).toLowerCase(), attrs[key]);
        } else {
          node.setAttribute(key, attrs[key]);
        }
      });
    }
    (children || []).forEach(function (child) {
      if (child === null || child === undefined) {
        return;
      }
      node.appendChild(typeof child === 'string' ? document.createTextNode(child) : child);
    });
    return node;
  };

  NL.debounce = function (fn, wait) {
    var timer = null;
    return function () {
      var args = arguments;
      var self = this;
      clearTimeout(timer);
      timer = setTimeout(function () {
        fn.apply(self, args);
      }, wait);
    };
  };

  NL.download = function (blob, filename) {
    var url = URL.createObjectURL(blob);
    var a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    setTimeout(function () {
      URL.revokeObjectURL(url);
      a.remove();
    }, 1000);
  };

  // Compact interface names for the link pills (prototype: Ethernet49 -> Et49).
  var IF_ABBREV = [
    [/^HundredGigabitEthernet/i, 'Hu'], [/^HundredGigE/i, 'Hu'],
    [/^FortyGigabitEthernet/i, 'Fo'], [/^FortyGigE/i, 'Fo'],
    [/^TwentyFiveGigE/i, 'Twe'], [/^TwentyFiveGigabitEthernet/i, 'Twe'],
    [/^TenGigabitEthernet/i, 'Te'], [/^TenGigE/i, 'Te'],
    [/^GigabitEthernet/i, 'Gi'], [/^FastEthernet/i, 'Fa'],
    [/^Ethernet/i, 'Et'], [/^Port-channel/i, 'Po'], [/^Bundle-Ether/i, 'BE']
  ];
  NL.shortIfName = function (name) {
    var text = String(name || '');
    for (var i = 0; i < IF_ABBREV.length; i++) {
      if (IF_ABBREV[i][0].test(text)) {
        return text.replace(IF_ABBREV[i][0], IF_ABBREV[i][1]);
      }
    }
    return text;
  };

  NL.getCookie = function (name) {
    var match = document.cookie.match(new RegExp('(^| )' + name + '=([^;]+)'));
    return match ? decodeURIComponent(match[2]) : null;
  };
})(window.NetLens = window.NetLens || {});