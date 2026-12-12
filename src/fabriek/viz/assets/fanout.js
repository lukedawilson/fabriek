/* Live cross-repo fanout landing page: poll the parent snapshot, patch the
   entry table in place, and link each row to its live child graph and the
   filtered Analytics view. Polling stops when the fanout reports finished. */
(function () {
  "use strict";

  var POLL_MS = 1000;
  var ROW_PARTS = 7;

  function el(id) {
    return document.getElementById(id);
  }

  function asText(value) {
    return value === null || value === undefined ? "" : String(value);
  }

  /* Theme ------------------------------------------------------------- */
  function applyTheme(theme) {
    if (document.documentElement.setAttribute) {
      document.documentElement.setAttribute("data-theme", theme);
      document.documentElement.setAttribute("class",
        theme === "dark" ? "cds-theme-zone-g100" : "cds-theme-zone-white");
    }
    var btn = el("theme-toggle");
    if (btn) {
      btn.setAttribute("aria-label", theme === "dark"
        ? "Switch to light theme" : "Switch to dark theme");
    }
  }

  function initialTheme() {
    try {
      var stored = window.localStorage
        && window.localStorage.getItem("adl-theme");
      if (stored === "dark" || stored === "light") { return stored; }
    } catch (err) { /* session-only */ }
    try {
      if (window.matchMedia
          && window.matchMedia("(prefers-color-scheme: light)").matches) {
        return "light";
      }
    } catch (err) { /* default dark */ }
    return "dark";
  }

  var theme = initialTheme();
  applyTheme(theme);

  /* Links ------------------------------------------------------------- */
  function fanoutIdFromPath(path) {
    var match = /^\/fanout\/([^\/]+)\/?$/.exec(path || "");
    return match ? decodeURIComponent(match[1]) : null;
  }

  function dataUrl(id) {
    return "/fanout/" + encodeURIComponent(id) + "/data";
  }

  function analyticsUrl(id) {
    return "/history?fanout=" + encodeURIComponent(id);
  }

  function rowAnalyticsUrl(id, source) {
    var url = analyticsUrl(id);
    if (source && source !== "(orchestrator)") {
      url += "&q=" + encodeURIComponent(source);
    }
    return url;
  }

  function stateClass(value) {
    var state = asText(value).toLowerCase();
    if (state === "passed") { return "badge status-success"; }
    if (state === "failed" || state === "aborted") {
      return "badge status-failed";
    }
    if (state === "skipped") { return "badge status-interrupted"; }
    if (state === "pending") { return "badge status-pending"; }
    return "badge status-running";
  }

  var currentId = fanoutIdFromPath(location.pathname);
  var rowNodes = {};
  var pollHandle = null;
  var stopped = false;
  var loadSequence = 0;
  var currentLiveLabel = "graph";
  var currentShowAnalytics = true;

  function setText(id, value) {
    var node = el(id);
    if (node) {
      node.textContent = value === null || value === undefined
        ? "" : String(value);
    }
  }

  function setMetric(id, value) {
    var node = el(id);
    if (node) {
      node.textContent = value === null || value === undefined
        ? "-" : String(value);
    }
  }

  function setHidden(node, hidden) {
    if (!node) { return; }
    node.hidden = !!hidden;
    if (node.setAttribute) {
      if (hidden) {
        node.setAttribute("hidden", "hidden");
      } else if (node.removeAttribute) {
        node.removeAttribute("hidden");
      }
    }
  }

  function setNotice(text) {
    setText("fanout-notice", text || "");
  }

  function updateHeader(id) {
    if (!id) { return; }
    var analyticsLink = el("analytics-link");
    if (analyticsLink) {
      analyticsLink.setAttribute("href", analyticsUrl(id));
    }
  }

  function renderTop(snapshot) {
    if (snapshot.fanout_id) { currentId = snapshot.fanout_id; }
    var heading = snapshot.title || ("Live " + asText(currentId));
    setText("fanout-heading", heading);
    document.title = heading;
    var badge = el("fanout-state");
    if (badge) {
      var state = asText(snapshot.state || "starting");
      badge.textContent = state;
      badge.setAttribute("class", stateClass(state));
    }
    var summary = snapshot.summary || {};
    setMetric("summary-repos", summary.repos);
    setMetric("summary-runs", summary.runs);
    setMetric("summary-passed", summary.passed);
    setMetric("summary-failed", summary.failed);
    var labels = snapshot.labels || {};
    setText("metric-repos", labels.repos || "Repos");
    setText("metric-runs", labels.runs || "Runs");
    setText("metric-passed", labels.passed || "Passed");
    setText("metric-failed", labels.failed || "Failed");
    if (Object.prototype.hasOwnProperty.call(snapshot, "hint")) {
      setText("fanout-hint", snapshot.hint);
    }
    currentShowAnalytics = snapshot.show_analytics !== false;
    setHidden(el("analytics-link"), !currentShowAnalytics);
    setHidden(el("analytics-header"), !currentShowAnalytics);
    currentLiveLabel = snapshot.live_label || "graph";
    updateHeader(currentId);
  }

  /* Rows -------------------------------------------------------------- */
  function createRow() {
    var row = document.createElement("cds-table-row");
    var cells = [];
    for (var i = 0; i < ROW_PARTS; i += 1) {
      var cell = document.createElement("cds-table-cell");
      row.appendChild(cell);
      cells.push(cell);
    }
    row._cells = cells;
    return row;
  }

  function setStateCell(cell, state, step) {
    cell.textContent = "";
    var span = document.createElement("span");
    span.setAttribute("class", stateClass(state));
    var text = asText(state);
    if (text === "running" && asText(step)) {
      text = asText(step);
    }
    span.textContent = text;
    cell.appendChild(span);
  }

  function setLinkCell(cell, href, label) {
    if (!href) {
      cell.textContent = "-";
      return;
    }
    var anchor = cell.childNodes && cell.childNodes[0];
    if (!anchor || String(anchor.tagName).toLowerCase() !== "a") {
      cell.textContent = "";
      anchor = document.createElement("a");
      cell.appendChild(anchor);
    }
    if (anchor.getAttribute("href") !== href) {
      anchor.setAttribute("href", href);
    }
    if (anchor.textContent !== label) {
      anchor.textContent = label;
    }
  }

  function updateRow(node, row, id) {
    var cells = node._cells;
    cells[0].textContent = asText(row.label || row.repo);
    cells[1].textContent = asText(row.source);
    cells[2].textContent = asText(row.branch);
    setStateCell(cells[3], row.state, row.step);
    cells[4].textContent = asText(row.age);
    setLinkCell(cells[5], row.live, currentLiveLabel);
    if (row.source === "(resolving)") {
      cells[6].textContent = "-";
    } else {
      setLinkCell(cells[6], rowAnalyticsUrl(id, row.source), "analytics");
    }
    setHidden(cells[6], !currentShowAnalytics);
  }

  function rowKey(row) {
    return asText(row.repo) + "\u0000" + asText(row.source);
  }

  function placeholderKey(row) {
    return asText(row.repo) + "\u0000(resolving)";
  }

  function renderRows(rows, id) {
    var body = el("fanout-body");
    var seen = {};
    var ordered = [];
    var i;
    var node;
    var key;
    for (i = 0; i < rows.length; i += 1) {
      var row = rows[i];
      key = rowKey(row);
      node = rowNodes[key];
      if (!node && row.source !== "(resolving)") {
        var oldKey = placeholderKey(row);
        if (rowNodes[oldKey]) {
          node = rowNodes[oldKey];
          delete rowNodes[oldKey];
        }
      }
      if (!node) { node = createRow(); }
      rowNodes[key] = node;
      updateRow(node, row, id);
      ordered.push(node);
      seen[key] = true;
    }
    Object.keys(rowNodes).forEach(function (staleKey) {
      if (seen[staleKey]) { return; }
      var stale = rowNodes[staleKey];
      if (stale.parentNode) { stale.parentNode.removeChild(stale); }
      delete rowNodes[staleKey];
    });
    if (body) {
      for (i = 0; i < ordered.length; i += 1) {
        var current = body.childNodes && body.childNodes[i];
        if (current !== ordered[i]) {
          body.insertBefore(ordered[i], current || null);
        }
      }
    }
    var real = 0;
    for (i = 0; i < rows.length; i += 1) {
      if (rows[i].source !== "(resolving)") { real += 1; }
    }
    setText("fanout-count", real + (real === 1 ? " entry" : " entries"));
  }

  function render(snapshot) {
    renderTop(snapshot);
    renderRows(snapshot.rows || [], currentId);
  }

  /* Polling ----------------------------------------------------------- */
  function cancelSchedule() {
    if (pollHandle !== null) {
      if (typeof window.clearTimeout === "function") {
        window.clearTimeout(pollHandle);
      }
      pollHandle = null;
    }
  }

  function schedule() {
    if (stopped) { return; }
    if (typeof window.setTimeout !== "function") { return; }
    pollHandle = window.setTimeout(load, POLL_MS);
  }

  function load() {
    cancelSchedule();
    if (!currentId) { return Promise.resolve(); }
    var requestId = loadSequence + 1;
    loadSequence = requestId;
    return fetch(dataUrl(currentId)).then(function (response) {
      if (response && response.ok === false) {
        throw new Error("HTTP " + response.status);
      }
      return response.json();
    }).then(function (snapshot) {
      if (requestId !== loadSequence) { return; }
      setNotice("");
      render(snapshot);
      if (snapshot && snapshot.state === "finished") {
        stopped = true;
        return;
      }
      schedule();
    }).catch(function (err) {
      if (requestId !== loadSequence) { return; }
      var detail = err && err.message ? err.message : String(err);
      setNotice("Live updates paused, showing the last good data: " + detail);
      schedule();
    });
  }

  /* Events ------------------------------------------------------------ */
  var themeButton = el("theme-toggle");
  if (themeButton && themeButton.addEventListener) {
    themeButton.addEventListener("click", function () {
      theme = theme === "dark" ? "light" : "dark";
      applyTheme(theme);
      try { window.localStorage.setItem("adl-theme", theme); }
      catch (err) { /* session-only */ }
    });
  }

  document.addEventListener("visibilitychange", function () {
    if (!document.hidden && !stopped) { load(); }
  });

  if (currentId) {
    updateHeader(currentId);
    load();
  }
}());
