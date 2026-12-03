/* Live cross-repo fanout landing page: poll the parent snapshot, patch the
   entry table in place, and link each row to its live child graph and the
   filtered History view. Polling stops when the fanout reports finished. */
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

  function historyUrl(id) {
    return "/history?fanout=" + encodeURIComponent(id);
  }

  function statsUrl(id) {
    return "/stats?fanout=" + encodeURIComponent(id);
  }

  function rowHistoryUrl(id, source) {
    var url = historyUrl(id);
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
    return "badge status-running";
  }

  var currentId = fanoutIdFromPath(location.pathname);
  var rowNodes = {};
  var pollHandle = null;
  var stopped = false;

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

  function setNotice(text) {
    setText("fanout-notice", text || "");
  }

  function updateHeader(id) {
    if (!id) { return; }
    var historyLink = el("history-link");
    if (historyLink) { historyLink.setAttribute("href", historyUrl(id)); }
    var statsLink = el("stats-link");
    if (statsLink) { statsLink.setAttribute("href", statsUrl(id)); }
  }

  function renderTop(snapshot) {
    if (snapshot.fanout_id) { currentId = snapshot.fanout_id; }
    setText("fanout-heading", "Fanout " + asText(currentId));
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

  function setStateCell(cell, state) {
    cell.textContent = "";
    var span = document.createElement("span");
    span.setAttribute("class", stateClass(state));
    span.textContent = asText(state);
    cell.appendChild(span);
  }

  function setLinkCell(cell, href, label, newTab) {
    cell.textContent = "";
    if (!href) {
      cell.textContent = "-";
      return;
    }
    var anchor = document.createElement("a");
    anchor.setAttribute("href", href);
    if (newTab) {
      anchor.setAttribute("target", "_blank");
      anchor.setAttribute("rel", "noopener");
    }
    anchor.textContent = label;
    cell.appendChild(anchor);
  }

  function updateRow(node, row, id) {
    var cells = node._cells;
    cells[0].textContent = asText(row.repo);
    cells[1].textContent = asText(row.source);
    cells[2].textContent = asText(row.branch);
    setStateCell(cells[3], row.state);
    cells[4].textContent = asText(row.age);
    setLinkCell(cells[5], row.live, "graph", true);
    if (row.source === "(resolving)") {
      cells[6].textContent = "-";
    } else {
      setLinkCell(cells[6], rowHistoryUrl(id, row.source), "history", false);
    }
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
    return fetch(dataUrl(currentId)).then(function (response) {
      if (response && response.ok === false) {
        throw new Error("HTTP " + response.status);
      }
      return response.json();
    }).then(function (snapshot) {
      setNotice("");
      render(snapshot);
      if (snapshot && snapshot.state === "finished") {
        stopped = true;
        return;
      }
      schedule();
    }).catch(function (err) {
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
