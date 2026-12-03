(function () {
  "use strict";

  var chart = null;
  var state = { payload: null, selected: [], fanout: null };
  var repoBoxes = [];
  var renderedRepoOptions = null;
  var loadSequence = 0;
  var inFlightSignature = null;
  var inFlightPromise = null;

  function el(id) { return document.getElementById(id); }

  function esc(value) {
    return String(value === null || value === undefined ? "" : value)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }

  function setText(id, value) {
    var node = el(id);
    if (node) { node.textContent = value === null || value === undefined ? "" : value; }
  }

  function show(node, visible) {
    if (node) { node.hidden = !visible; }
  }

  function focusKey(node) {
    if (!node) { return null; }
    var key = { tag: node.tagName || "" };
    var get = node.getAttribute;
    if (get) {
      var href = get.call(node, "href");
      if (href) { key.href = href; }
      var repoId = get.call(node, "data-repo-id");
      if (repoId) { key.repoId = repoId; }
    }
    return key;
  }

  function sameFocusKey(a, b) {
    if (!a || !b || a.tag !== b.tag) { return false; }
    return a.href === b.href && a.repoId === b.repoId;
  }

  function captureFocus(container) {
    var active = document.activeElement;
    if (!container || !active) { return null; }
    if (container.contains && !container.contains(active)) { return null; }
    return focusKey(active);
  }

  function restoreFocus(container, key) {
    if (!container || !key || !container.querySelectorAll) { return; }
    var nodes = container.querySelectorAll("*");
    for (var i = 0; i < nodes.length; i++) {
      if (sameFocusKey(focusKey(nodes[i]), key)) {
        if (nodes[i].focus) { nodes[i].focus(); }
        return;
      }
    }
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
      var stored = window.localStorage && window.localStorage.getItem("adl-theme");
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

  function token(name) {
    return getComputedStyle(document.documentElement)
      .getPropertyValue(name).trim();
  }

  function num(value) {
    return (value === null || value === undefined) ? "--" : String(value);
  }

  function pct(value) {
    return (value === null || value === undefined) ? "--" : value + "%";
  }

  /* Window ------------------------------------------------------------ */
  function windowPreset() {
    var radios = document.querySelectorAll('#window-field input[name="window"]');
    for (var i = 0; i < radios.length; i++) {
      if (radios[i].checked) { return radios[i].value; }
    }
    return "30";
  }

  function isoDate(date) {
    return date.toISOString().slice(0, 10);
  }

  function windowRange() {
    var preset = windowPreset();
    if (preset === "custom") {
      return {
        since: (el("since") && el("since").value) || "",
        until: (el("until") && el("until").value) || ""
      };
    }
    var days = parseInt(preset, 10) || 30;
    var until = new Date();
    until.setUTCDate(until.getUTCDate() + 1);
    var since = new Date(until.getTime());
    since.setUTCDate(since.getUTCDate() - days);
    return { since: isoDate(since), until: isoDate(until) };
  }

  function setWindowFromParams(params) {
    var since = params.get("since") || "";
    var until = params.get("until") || "";
    if (el("since")) { el("since").value = since; }
    if (el("until")) { el("until").value = until; }
    var preset = params.get("window") || (since || until ? "custom" : "30");
    var radios = document.querySelectorAll('#window-field input[name="window"]');
    for (var i = 0; i < radios.length; i++) {
      radios[i].checked = (radios[i].value === preset);
    }
    if (preset !== "custom") {
      var range = windowRange();
      if (el("since")) { el("since").value = range.since; }
      if (el("until")) { el("until").value = range.until; }
    }
  }

  /* Filters ----------------------------------------------------------- */
  function filtersFromInputs() {
    var params = new URLSearchParams();
    params.set("window", windowPreset());
    var range = windowRange();
    if (range.since) { params.set("since", range.since); }
    if (range.until) { params.set("until", range.until); }
    for (var i = 0; i < state.selected.length; i++) {
      params.append("repo", state.selected[i]);
    }
    if (state.fanout) { params.set("fanout", state.fanout); }
    return params;
  }

  function repoOptions() {
    var container = el("repo-options");
    if (!container) { return; }
    var repos = (state.payload && state.payload.repo_options) || [];
    var signature = repos.map(function (row) {
      return String(row.id) + "\u0000" + String(row.repo);
    }).join("\u0001");
    if (signature === renderedRepoOptions) {
      for (var j = 0; j < repoBoxes.length; j++) {
        var boxId = repoBoxes[j].getAttribute
          ? repoBoxes[j].getAttribute("value") : null;
        repoBoxes[j].checked = state.selected.indexOf(boxId) !== -1;
      }
      return;
    }
    renderedRepoOptions = signature;
    repoBoxes = [];
    var html = repos.map(function (row) {
      var id = row.id;
      var checked = state.selected.indexOf(id) !== -1 ? " checked" : "";
      return '<cds-checkbox name="repo" value="' + esc(id) + '"'
        + checked + ">" + esc(row.repo) + "</cds-checkbox>";
    }).join("");
    container.innerHTML = html;
    var boxes = container.querySelectorAll
      ? container.querySelectorAll("cds-checkbox") : [];
    for (var i = 0; i < boxes.length; i++) {
      repoBoxes.push(boxes[i]);
      boxes[i].addEventListener("cds-checkbox-changed", function (event) {
        var target = (event && event.target) || this;
        var id = target.getAttribute ? target.getAttribute("value") : null;
        if (id === null) { return; }
        var index = state.selected.indexOf(id);
        if (target.checked && index === -1) { state.selected.push(id); }
        if (!target.checked && index !== -1) { state.selected.splice(index, 1); }
        load();
      });
    }
  }

  function fanoutChip() {
    var chip = el("fanout-chip");
    setText("fanout-id", state.fanout || "");
    show(chip, Boolean(state.fanout));
  }

  /* Table ------------------------------------------------------------- */
  function viewHref(row) {
    var query = new URLSearchParams();
    var range = windowRange();
    query.set("repo", row.repo_id || "(unattributed)");
    if (range.since) { query.set("since", range.since); }
    if (range.until) { query.set("until", range.until); }
    if (state.fanout) { query.set("fanout", state.fanout); }
    return "/history?" + query.toString();
  }

  function renderTable(payload) {
    var body = el("stats-body");
    if (!body) { return; }
    var focus = captureFocus(body);
    var rows = (payload.stats && payload.stats.repos) || [];
    setText("repo-count", rows.length + " repo" + (rows.length === 1 ? "" : "s"));
    if (!rows.length) {
      body.innerHTML = '<cds-table-row><cds-table-cell class="empty">'
        + "No repos match these filters.</cds-table-cell></cds-table-row>";
      restoreFocus(body, focus);
      return;
    }
    body.innerHTML = rows.map(function (row) {
      var counts = row.counts || {};
      var rates = row.rates || {};
      return "<cds-table-row>"
        + "<cds-table-cell>" + esc(row.repo) + "</cds-table-cell>"
        + '<cds-table-cell class="mono num">' + num(row.runs) + "</cds-table-cell>"
        + '<cds-table-cell class="mono num">' + num(counts.success) + "</cds-table-cell>"
        + '<cds-table-cell class="mono num">' + num(counts.failed) + "</cds-table-cell>"
        + '<cds-table-cell class="mono num">' + num(counts.interrupted) + "</cds-table-cell>"
        + '<cds-table-cell class="mono num">' + num(counts.running) + "</cds-table-cell>"
        + '<cds-table-cell class="mono num">' + num(counts.unreadable) + "</cds-table-cell>"
        + '<cds-table-cell class="mono num">' + pct(rates.success) + "</cds-table-cell>"
        + '<cds-table-cell class="mono num">' + num(row.wall_time_seconds) + "s</cds-table-cell>"
        + '<cds-table-cell><a data-repo-id="' + esc(row.repo_id || "")
        + '" href="' + esc(viewHref(row)) + '">view</a></cds-table-cell>'
        + "</cds-table-row>";
    }).join("");
    restoreFocus(body, focus);
  }

  /* Chart ------------------------------------------------------------- */
  function dayFromIso(value) {
    var day = new Date(String(value) + "T00:00:00Z");
    return isNaN(day.getTime()) ? null : day;
  }

  function dailyDates(rows) {
    var range = windowRange();
    var start = range.since ? dayFromIso(range.since) : null;
    var end = range.until ? dayFromIso(range.until) : null;
    if (!start || !end || start.getTime() >= end.getTime()) {
      var days = {};
      rows.forEach(function (row) {
        Object.keys(row.runs_per_day || {}).forEach(function (day) {
          days[day] = true;
        });
      });
      var keys = Object.keys(days).sort();
      if (!keys.length) { return []; }
      start = dayFromIso(keys[0]);
      end = dayFromIso(keys[keys.length - 1]);
      end.setUTCDate(end.getUTCDate() + 1);
    }
    var dates = [];
    for (var day = new Date(start.getTime());
         day.getTime() < end.getTime();
         day.setUTCDate(day.getUTCDate() + 1)) {
      dates.push(day.toISOString().slice(0, 10));
    }
    return dates;
  }

  function renderChart(payload) {
    var mount = el("chart-runs");
    if (!mount || typeof echarts === "undefined") { return; }
    var rows = (payload.stats && payload.stats.repos) || [];
    var dates = dailyDates(rows);
    var colors = {
      text: token("--cds-text-primary") || "#EEF1F3",
      line: token("--cds-border-subtle-01") || "#2E353B"
    };
    var series = rows.map(function (row) {
      return {
        name: row.repo,
        type: "line",
        smooth: false,
        data: dates.map(function (day) {
          return (row.runs_per_day || {})[day] || 0;
        })
      };
    });
    if (!chart) { chart = echarts.init(mount, null, { renderer: "svg" }); }
    chart.setOption({
      backgroundColor: "transparent",
      textStyle: { color: colors.text },
      tooltip: { trigger: "axis" },
      legend: { textStyle: { color: colors.text } },
      grid: { left: 40, right: 20, top: 40, bottom: 30 },
      xAxis: {
        type: "category", data: dates,
        axisLine: { lineStyle: { color: colors.line } },
        axisLabel: { color: colors.text }
      },
      yAxis: {
        type: "value",
        axisLine: { lineStyle: { color: colors.line } },
        axisLabel: { color: colors.text },
        splitLine: { lineStyle: { color: colors.line } }
      },
      series: series
    }, true);
  }

  /* Load -------------------------------------------------------------- */
  function load() {
    var params = filtersFromInputs();
    var signature = params.toString();
    if (inFlightPromise && inFlightSignature === signature) {
      return inFlightPromise;
    }
    var requestId = ++loadSequence;
    var query = signature;
    try {
      history.replaceState(null, "", query ? "?" + query : location.pathname);
    } catch (err) { /* history API optional */ }
    var promise = fetch("/stats/data" + (query ? "?" + query : ""))
      .then(function (response) {
        return response.json().then(function (payload) {
          return { ok: response.ok, payload: payload };
        });
      })
      .then(function (result) {
        if (requestId !== loadSequence) { return; }
        if (!result.ok) {
          setText("stats-notice", result.payload.error || "request failed");
          return;
        }
        setText("stats-notice", result.payload.notice || "");
        state.payload = result.payload;
        renderTable(result.payload);
        renderChart(result.payload);
        repoOptions();
      })
      .catch(function () {
        if (requestId !== loadSequence) { return; }
        setText("stats-notice", "failed to load stats");
      })
      .then(function () {
        if (requestId === loadSequence && inFlightPromise === promise) {
          inFlightPromise = null;
          inFlightSignature = null;
        }
      });
    inFlightPromise = promise;
    inFlightSignature = signature;
    return promise;
  }

  function init() {
    var params = new URLSearchParams(location.search);
    state.selected = params.getAll("repo");
    state.fanout = params.get("fanout");
    setWindowFromParams(params);
    fanoutChip();

    var form = el("filters");
    if (form) {
      form.addEventListener("submit", function (event) {
        event.preventDefault();
      });
    }
    var autoApply = function () { load(); };
    var applyWindow = function () {
      var preset = windowPreset();
      if (preset !== "custom") {
        var range = windowRange();
        if (el("since")) { el("since").value = range.since; }
        if (el("until")) { el("until").value = range.until; }
      }
      load();
    };
    var applyCustom = function () {
      var options = document.querySelectorAll(
        '#window-field input[name="window"]');
      for (var i = 0; i < options.length; i++) {
        options[i].checked = (options[i].value === "custom");
      }
      load();
    };
    var radios = document.querySelectorAll('#window-field input[name="window"]');
    for (var i = 0; i < radios.length; i++) {
      radios[i].addEventListener("change", applyWindow);
    }
    var field = el("since");
    if (field) { field.addEventListener("change", applyCustom); }
    field = el("until");
    if (field) { field.addEventListener("change", applyCustom); }
    var clear = el("fanout-clear");
    if (clear) {
      clear.addEventListener("click", function () {
        state.fanout = null;
        fanoutChip();
        load();
      });
    }
    var reset = el("reset");
    if (reset) {
      reset.addEventListener("click", function () {
        state.selected = [];
        state.fanout = null;
        var windowRadios = document.querySelectorAll(
          '#window-field input[name="window"]');
        for (var i = 0; i < windowRadios.length; i++) {
          windowRadios[i].checked = (windowRadios[i].value === "30");
        }
        var range = windowRange();
        if (el("since")) { el("since").value = range.since; }
        if (el("until")) { el("until").value = range.until; }
        var boxes = el("repo-options")
          ? el("repo-options").querySelectorAll("cds-checkbox") : [];
        for (var j = 0; j < boxes.length; j++) { boxes[j].checked = false; }
        fanoutChip();
        load();
      });
    }
    var themeButton = el("theme-toggle");
    if (themeButton) {
      themeButton.addEventListener("click", function () {
        theme = theme === "dark" ? "light" : "dark";
        applyTheme(theme);
        try { window.localStorage.setItem("adl-theme", theme); }
        catch (err) { /* session-only */ }
        if (chart) { chart.dispose(); chart = null; }
        if (state.payload) { renderChart(state.payload); }
      });
    }
    window.addEventListener("resize", function () {
      if (chart) { chart.resize(); }
    });
    if (window.setInterval) {
      window.setInterval(function () {
        if (!document.hidden) { load(); }
      }, 5000);
    }
    load();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
