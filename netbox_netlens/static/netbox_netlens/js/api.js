(function (NL) {
  'use strict';

  function buildQuery(params) {
    var search = new URLSearchParams();
    Object.keys(params).forEach(function (key) {
      var value = params[key];
      if (value === null || value === undefined || value === '') {
        return;
      }
      // Repeated params (multi-select filters) are arrays: send each value.
      [].concat(value).forEach(function (v) {
        if (v !== null && v !== undefined && v !== '') {
          search.append(key, v);
        }
      });
    });
    return search.toString();
  }

  NL.fetchGraph = function (params) {
    var url = NL.CONFIG.api.graph + '?' + buildQuery(params);
    return fetch(url, {
      credentials: 'same-origin',
      headers: {'Accept': 'application/json'}
    }).then(function (response) {
      if (!response.ok) {
        return response.json().then(function (body) {
          throw new Error(typeof body === 'string' ? body : JSON.stringify(body));
        });
      }
      return response.json();
    });
  };
})(window.NetLens = window.NetLens || {});