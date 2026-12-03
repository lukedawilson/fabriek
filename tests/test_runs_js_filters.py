"""Regression: runs page filters auto-apply; Refresh/Apply are gone.

The list page used to wait for a form submit (Apply) to reload and
offered a Refresh button. Both were removed: date and status inputs
reload the list as soon as they change, Reset clears and reloads, and
the form submit (Enter in a date field) only prevents a page reload.

The prod asset is an IIFE, so the test boots it in a node vm with a
recording DOM stub: fetch URLs and per-element listener registrations
are captured, then the submit/change/click paths are fired to prove
which inputs trigger a reload.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RUNS_JS = ROOT / "src" / "fabriek" / "viz" / "assets" / "runs.js"

pytestmark = pytest.mark.skipif(
    shutil.which("node") is None, reason="node required to exercise runs.js"
)

DRIVER = r"""
"use strict";
const fs = require("fs");
const vm = require("vm");

const source = fs.readFileSync(process.argv[2], "utf8");

function makeEl(id) {
  return {
    id: id, value: "", checked: false, hidden: false, listeners: {}, _attrs: {},
    setAttribute: function (k, v) { this._attrs[k] = v; },
    getAttribute: function (k) { return (k in this._attrs) ? this._attrs[k] : null; },
    removeAttribute: function () {},
    addEventListener: function (type, fn) {
      (this.listeners[type] || (this.listeners[type] = [])).push(fn);
    },
    fire: function (type, event) {
      (this.listeners[type] || []).forEach(function (fn) {
        fn(event || { preventDefault: function () {} });
      });
    }
  };
}

const els = {};
const statusBoxes = [];
for (let i = 0; i < 4; i++) { statusBoxes.push(makeEl("status-" + i)); }

const fetchCalls = [];
const replaceCalls = [];
const sandbox = {
  window: {
    matchMedia: () => undefined,
    localStorage: { getItem: () => null, setItem: () => {} },
    addEventListener: () => {}
  },
  document: {
    readyState: "complete", // boot init() immediately
    hidden: false,
    addEventListener: () => {},
    getElementById: (id) => {
      if (!(id in els)) { els[id] = makeEl(id); }
      return els[id];
    },
    querySelectorAll: (sel) => {
      if (sel === 'cds-checkbox') { return statusBoxes; }
      return [];
    },
    documentElement: { setAttribute: () => {} }
  },
  location: { pathname: "/history", search: "" },
  history: { replaceState: (state, title, url) => { replaceCalls.push(url); } },
  fetch: (url) => { fetchCalls.push(url); return new Promise(() => {}); },
  URLSearchParams
};
vm.runInNewContext(source, sandbox);

const base = fetchCalls.length;

let prevented = false;
els.filters.fire("submit", { preventDefault: () => { prevented = true; } });
const afterSubmit = fetchCalls.length;

els.since.value = "2026-11-01";
els.since.fire("change");
const afterSinceChange = fetchCalls.length;
const urlAfterSinceChange = fetchCalls[fetchCalls.length - 1];

els.reset.fire("click");
const afterReset = fetchCalls.length;
const urlAfterReset = fetchCalls[fetchCalls.length - 1];

process.stdout.write(JSON.stringify({
  bootFetches: base,
  submitPrevented: prevented,
  fetchesAfterSubmit: afterSubmit,
  fetchesAfterSinceChange: afterSinceChange,
  urlAfterSinceChange: urlAfterSinceChange,
  fetchesAfterReset: afterReset,
  urlAfterReset: urlAfterReset,
  sinceValueAfterReset: els.since.value,
  filtersEvents: Object.keys(els.filters.listeners),
  sinceEvents: Object.keys(els.since.listeners),
  untilEvents: Object.keys(els.until.listeners),
  resetEvents: Object.keys(els.reset.listeners),
  statusEvents: statusBoxes.map((b) => Object.keys(b.listeners)),
  queriedApply: "apply" in els,
  queriedRefresh: "refresh" in els
}));
"""


@pytest.fixture
def boot_runs_js(tmp_path):
    driver = tmp_path / "driver.js"
    driver.write_text(DRIVER, encoding="utf-8")
    proc = subprocess.run(
        ["node", str(driver), str(RUNS_JS)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"node driver failed: {proc.stderr}"
    return json.loads(proc.stdout)


def test_boot_loads_once(boot_runs_js):
    assert boot_runs_js["bootFetches"] == 1


def test_submit_does_not_reload(boot_runs_js):
    assert boot_runs_js["submitPrevented"]
    assert boot_runs_js["fetchesAfterSubmit"] == boot_runs_js["bootFetches"]


def test_date_change_reloads(boot_runs_js):
    assert boot_runs_js["fetchesAfterSinceChange"] == 2
    assert "since=2026-11-01" in boot_runs_js["urlAfterSinceChange"]


def test_reset_clears_and_reloads(boot_runs_js):
    assert boot_runs_js["fetchesAfterReset"] == 3
    assert boot_runs_js["sinceValueAfterReset"] == ""
    assert boot_runs_js["urlAfterReset"] == "/history/data"


def test_auto_apply_bindings(boot_runs_js):
    assert boot_runs_js["filtersEvents"] == ["submit"]
    assert boot_runs_js["sinceEvents"] == ["change"]
    assert boot_runs_js["untilEvents"] == ["change"]
    assert boot_runs_js["resetEvents"] == ["click"]
    assert all(events == ["cds-checkbox-changed"]
               for events in boot_runs_js["statusEvents"])


def test_apply_and_refresh_are_gone(boot_runs_js):
    assert not boot_runs_js["queriedApply"], (
        "runs.js must not reference the removed Apply button")
    assert not boot_runs_js["queriedRefresh"], (
        "runs.js must not reference the removed Refresh button")


DRIVER_COMPOSE = r"""
"use strict";
const fs = require("fs");
const vm = require("vm");
const source = fs.readFileSync(process.argv[2], "utf8");

function makeEl(id) {
  return {
    id: id, value: "", checked: false, hidden: false, listeners: {}, _attrs: {},
    setAttribute: function (k, v) { this._attrs[k] = v; },
    getAttribute: function (k) { return (k in this._attrs) ? this._attrs[k] : null; },
    removeAttribute: function () {},
    addEventListener: function (type, fn) {
      (this.listeners[type] || (this.listeners[type] = [])).push(fn);
    },
    fire: function (type, event) {
      (this.listeners[type] || []).forEach(function (fn) {
        fn(event || { preventDefault: function () {} });
      });
    }
  };
}

const els = {};
const statusBoxes = [makeEl("status-failed"), makeEl("status-success")];
statusBoxes[0]._attrs.value = "failed";
statusBoxes[1]._attrs.value = "success";

const fetchCalls = [];
const sandbox = {
  window: {
    matchMedia: () => undefined,
    localStorage: { getItem: () => null, setItem: () => {} },
    addEventListener: () => {}
  },
  document: {
    readyState: "complete",
    hidden: false,
    addEventListener: () => {},
    getElementById: (id) => {
      if (!(id in els)) { els[id] = makeEl(id); }
      return els[id];
    },
    querySelectorAll: (sel) => {
      if (sel === "cds-checkbox") { return statusBoxes; }
      return [];
    },
    documentElement: { setAttribute: () => {} }
  },
  location: {
    pathname: "/history",
    search: "?repo=%2Frepos%2Fapi&repo=%2Frepos%2Fweb&fanout=fid&q=unit&status=failed"
  },
  history: { replaceState: () => {} },
  fetch: (url) => { fetchCalls.push(url); return new Promise(() => {}); },
  URLSearchParams
};
vm.runInNewContext(source, sandbox);

const bootUrl = fetchCalls[0];
const bootCount = fetchCalls.length;

els.q.value = "auth";
els.q.fire("change");
const afterSearch = fetchCalls[fetchCalls.length - 1];

els["fanout-clear"].fire("click");
const afterClear = fetchCalls[fetchCalls.length - 1];

els.reset.fire("click");
const afterReset = fetchCalls[fetchCalls.length - 1];

process.stdout.write(JSON.stringify({
  bootUrl: bootUrl,
  bootCount: bootCount,
  afterSearch: afterSearch,
  afterClear: afterClear,
  afterReset: afterReset
}));
"""


@pytest.fixture
def boot_compose(tmp_path):
    driver = tmp_path / "compose.js"
    driver.write_text(DRIVER_COMPOSE, encoding="utf-8")
    proc = subprocess.run(
        ["node", str(driver), str(RUNS_JS)],
        capture_output=True, text=True, check=False)
    assert proc.returncode == 0, f"node driver failed: {proc.stderr}"
    return json.loads(proc.stdout)


def _query(url):
    return url.split("?", 1)[1] if "?" in url else ""


def test_deep_linked_repo_and_fanout_and_search_compose(boot_compose):
    query = _query(boot_compose["bootUrl"])
    assert "repo=%2Frepos%2Fapi" in query
    assert "repo=%2Frepos%2Fweb" in query
    assert "fanout=fid" in query
    assert "q=unit" in query
    assert "status=failed" in query


def test_search_change_reloads_with_new_value(boot_compose):
    assert "q=auth" in _query(boot_compose["afterSearch"])


def test_fanout_clear_drops_only_the_fanout_filter(boot_compose):
    query = _query(boot_compose["afterClear"])
    assert "fanout=" not in query
    assert "repo=" in query


def test_reset_clears_every_new_filter(boot_compose):
    assert boot_compose["afterReset"] == "/history/data"


def test_repo_checkboxes_use_ids_but_display_aliases():
    js = RUNS_JS.read_text(encoding="utf-8")
    assert 'value="\' + esc(id) + \'"' in js
    assert "option.repo" in js


DRIVER_STATS_HREF = r"""
"use strict";
const fs = require("fs");
const vm = require("vm");
const source = fs.readFileSync(process.argv[2], "utf8");

function makeEl(id) {
  return {
    id: id, value: "", checked: false, hidden: false, listeners: {}, _attrs: {},
    setAttribute: function (k, v) { this._attrs[k] = v; },
    getAttribute: function (k) { return (k in this._attrs) ? this._attrs[k] : null; },
    removeAttribute: function () {},
    addEventListener: function (type, fn) {
      (this.listeners[type] || (this.listeners[type] = [])).push(fn);
    },
    fire: function (type, event) {
      (this.listeners[type] || []).forEach(function (fn) {
        fn(event || { preventDefault: function () {} });
      });
    }
  };
}

const els = {};
const statusBoxes = [makeEl("status-failed"), makeEl("status-success")];
statusBoxes[0]._attrs.value = "failed";
statusBoxes[1]._attrs.value = "success";

const sandbox = {
  window: {
    matchMedia: () => undefined,
    localStorage: { getItem: () => null, setItem: () => {} },
    addEventListener: () => {}
  },
  document: {
    readyState: "complete",
    hidden: false,
    addEventListener: () => {},
    getElementById: (id) => {
      if (!(id in els)) { els[id] = makeEl(id); }
      return els[id];
    },
    querySelectorAll: (sel) => {
      if (sel === "cds-checkbox") { return statusBoxes; }
      return [];
    },
    documentElement: { setAttribute: () => {} }
  },
  location: {
    pathname: "/history",
    search: "?repo=%2Frepos%2Fapi&repo=%2Frepos%2Fweb&fanout=fid&q=unit&status=failed"
  },
  history: { replaceState: () => {} },
  fetch: () => new Promise(() => {}),
  URLSearchParams
};
vm.runInNewContext(source, sandbox);

const statsLink = els["stats-link"];
process.stdout.write(JSON.stringify({
  hasLink: Boolean(statsLink),
  href: statsLink ? statsLink._attrs.href : null
}));
"""


@pytest.fixture
def boot_stats_href(tmp_path):
    driver = tmp_path / "stats_href.js"
    driver.write_text(DRIVER_STATS_HREF, encoding="utf-8")
    proc = subprocess.run(
        ["node", str(driver), str(RUNS_JS)],
        capture_output=True, text=True, check=False)
    assert proc.returncode == 0, f"node driver failed: {proc.stderr}"
    return json.loads(proc.stdout)


def test_runs_page_has_no_stats_header_link(boot_stats_href):
    assert not boot_stats_href["hasLink"]
    assert boot_stats_href["href"] is None


DRIVER_STATS_PAGE = r"""
"use strict";
const fs = require("fs");
const vm = require("vm");
const source = fs.readFileSync(process.argv[2], "utf8");

function makeEl(id) {
  return {
    id: id, value: "", checked: false, hidden: false, listeners: {}, _attrs: {},
    innerHTML: "",
    setAttribute: function (k, v) { this._attrs[k] = v; },
    getAttribute: function (k) { return (k in this._attrs) ? this._attrs[k] : null; },
    removeAttribute: function () {},
    addEventListener: function (type, fn) {
      (this.listeners[type] || (this.listeners[type] = [])).push(fn);
    },
    fire: function (type, event) {
      (this.listeners[type] || []).forEach(function (fn) {
        fn(event || { preventDefault: function () {} });
      });
    }
  };
}

const els = {};
const windowRadios = ["7", "30", "90", "custom"].map(function (value) {
  const radio = makeEl("win-" + value);
  radio.value = value;
  return radio;
});
const payload = {
  notice: "",
  repo_options: [{ id: "/repos/api", repo: "api" }],
  stats: { repos: [
    { repo: "api", repo_id: "/repos/api", runs: 2,
      counts: { success: 1, failed: 1, interrupted: 0, running: 0, unreadable: 0 },
      rates: { success: 50, failed: 50, interrupted: 0, running: 0, unreadable: 0 },
      wall_time_seconds: 100, runs_per_day: { "2026-12-03": 2 } },
    { repo: "(unattributed)", repo_id: "", runs: 1,
      counts: { success: 1, failed: 0, interrupted: 0, running: 0, unreadable: 0 },
      rates: { success: 100, failed: 0, interrupted: 0, running: 0, unreadable: 0 },
      wall_time_seconds: 5, runs_per_day: { "2026-12-02": 1 } }
  ] }
};
const sandbox = {
  window: {
    matchMedia: () => undefined,
    localStorage: { getItem: () => null, setItem: () => {} },
    addEventListener: () => {}
  },
  document: {
    readyState: "complete",
    hidden: false,
    addEventListener: () => {},
    getElementById: (id) => {
      if (!(id in els)) { els[id] = makeEl(id); }
      return els[id];
    },
    querySelectorAll: (sel) => {
      if (String(sel).indexOf("window") !== -1) { return windowRadios; }
      return [];
    },
    documentElement: { setAttribute: () => {} }
  },
  location: {
    pathname: "/stats",
    search: "?repo=%2Frepos%2Fapi&fanout=fid&window=custom&since=2026-12-01&until=2026-12-04"
  },
  history: { replaceState: () => {} },
  fetch: () => Promise.resolve({
    ok: true, json: () => Promise.resolve(payload)
  }),
  URLSearchParams
};
vm.runInNewContext(source, sandbox);
setTimeout(function () {
  process.stdout.write(JSON.stringify({
    body: els["stats-body"] ? els["stats-body"].innerHTML : ""
  }));
}, 0);
"""


@pytest.fixture
def boot_stats_page(tmp_path):
    driver = tmp_path / "stats_page.js"
    driver.write_text(DRIVER_STATS_PAGE, encoding="utf-8")
    proc = subprocess.run(
        ["node", str(driver), str(ROOT / "src" / "fabriek" / "viz"
                                     / "assets" / "stats.js")],
        capture_output=True, text=True, check=False)
    assert proc.returncode == 0, f"node driver failed: {proc.stderr}"
    return json.loads(proc.stdout)


def test_stats_rows_drill_down_by_repo_id_and_window(boot_stats_page):
    body = boot_stats_page["body"]
    assert 'href="/history?' in body
    assert "repo=%2Frepos%2Fapi" in body
    assert "repo=%28unattributed%29" in body
    assert "since=2026-12-01" in body
    assert "until=2026-12-04" in body
    assert "fanout=fid" in body


DRIVER_REPO_CHECKBOXES = r"""
"use strict";
const fs = require("fs");
const vm = require("vm");
const source = fs.readFileSync(process.argv[2], "utf8");

function makeEl(id) {
  return {
    id: id, value: "", checked: false, hidden: false, listeners: {}, _attrs: {},
    textContent: "", innerHTML: "",
    setAttribute: function (k, v) { this._attrs[k] = v; },
    getAttribute: function (k) { return (k in this._attrs) ? this._attrs[k] : null; },
    removeAttribute: function () {},
    addEventListener: function (type, fn) {
      (this.listeners[type] || (this.listeners[type] = [])).push(fn);
    },
    fire: function (type, event) {
      (this.listeners[type] || []).forEach(function (fn) {
        fn(event || { preventDefault: function () {} });
      });
    }
  };
}

function makeContainer(id) {
  const node = makeEl(id);
  let children = [];
  Object.defineProperty(node, "innerHTML", {
    get: function () { return ""; },
    set: function (html) {
      children = [];
      const re = /<cds-checkbox[^>]*value="([^"]*)"[^>]*>([\s\S]*?)<\/cds-checkbox>/g;
      let match = re.exec(html);
      while (match) {
        const child = makeEl("repo-" + match[1]);
        child._attrs.value = match[1];
        child.textContent = match[2];
        children.push(child);
        match = re.exec(html);
      }
    }
  });
  node.querySelectorAll = function (sel) {
    return sel === "cds-checkbox" ? children : [];
  };
  node.children = function () { return children; };
  return node;
}

const els = {};
const repoContainer = makeContainer("repo-options");
const statusBoxes = [makeEl("status-failed")];
statusBoxes[0]._attrs.value = "failed";
const payload = {
  notice: "",
  records: [],
  metrics: {},
  repo_options: [
    { id: "/repos/api", repo: "api" },
    { id: "/repos/web", repo: "web" }
  ]
};
const fetchCalls = [];
const sandbox = {
  window: {
    matchMedia: () => undefined,
    localStorage: { getItem: () => null, setItem: () => {} },
    addEventListener: () => {}
  },
  document: {
    readyState: "complete",
    hidden: false,
    addEventListener: () => {},
    getElementById: (id) => {
      if (id === "repo-options") { return repoContainer; }
      if (!(id in els)) { els[id] = makeEl(id); }
      return els[id];
    },
    querySelectorAll: (sel) => {
      if (sel === "cds-checkbox") { return statusBoxes; }
      return [];
    },
    documentElement: { setAttribute: () => {} }
  },
  location: { pathname: "/history", search: "" },
  history: { replaceState: () => {} },
  fetch: (url) => {
    fetchCalls.push(url);
    return Promise.resolve({ ok: true, json: () => Promise.resolve(payload) });
  },
  URLSearchParams
};
vm.runInNewContext(source, sandbox);

setTimeout(function () {
  const before = repoContainer.children();
  const saved = before[0];
  saved._focused = true;
  saved.checked = true;
  els.since.value = "2026-11-01";
  els.since.fire("change");
  setTimeout(function () {
    const after = repoContainer.children();
    process.stdout.write(JSON.stringify({
      bootBoxes: before.length,
      afterBoxes: after.length,
      sameNode: after[0] === saved,
      stillFocused: saved._focused === true,
      fetchCount: fetchCalls.length
    }));
  }, 0);
}, 0);
"""


@pytest.fixture
def boot_repo_checkboxes(tmp_path):
    driver = tmp_path / "repo_checkboxes.js"
    driver.write_text(DRIVER_REPO_CHECKBOXES, encoding="utf-8")
    proc = subprocess.run(
        ["node", str(driver), str(RUNS_JS)],
        capture_output=True, text=True, check=False)
    assert proc.returncode == 0, f"node driver failed: {proc.stderr}"
    return json.loads(proc.stdout)


def test_repo_checkbox_nodes_survive_an_unchanged_reload(
        boot_repo_checkboxes):
    result = boot_repo_checkboxes
    assert result["bootBoxes"] == 2
    assert result["afterBoxes"] == 2
    assert result["sameNode"], "the checkbox node was rebuilt on reload"
    assert result["stillFocused"], "focus state was lost on reload"
    assert result["fetchCount"] >= 2


ADV_DRIVER = r"""
"use strict";
const fs = require("fs");
const vm = require("vm");
const source = fs.readFileSync(process.argv[2], "utf8");
const mode = process.argv[3];
const search = process.argv[4] || "";
const pathname = process.argv[5] || "/history";

function decode(value) {
  return String(value).replace(/&amp;/g, "&").replace(/&quot;/g, '"')
    .replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&#39;/g, "'");
}

function makeNode(tagName, attrs) {
  const node = {
    tagName: tagName, _attrs: attrs || {}, parent: null, focusCalled: false,
    listeners: {}, value: "", checked: false, hidden: false, textContent: "",
    innerHTML: "",
    setAttribute: function (k, v) { this._attrs[k] = v; },
    getAttribute: function (k) { return k in this._attrs ? this._attrs[k] : null; },
    addEventListener: function (t, fn) {
      (this.listeners[t] || (this.listeners[t] = [])).push(fn);
    },
    fire: function (t, ev) {
      (this.listeners[t] || []).forEach(function (fn) {
        fn(ev || { preventDefault: function () {} });
      });
    },
    focus: function () { this.focusCalled = true; sandbox.document.activeElement = this; },
    closest: function (sel) {
      let n = this;
      while (n) {
        if (sel === "[data-run-id]"
            && n._attrs["data-run-id"] !== undefined) { return n; }
        if (sel === "details.metric-expander" && n.tagName === "DETAILS"
            && n._attrs["class"] === "metric-expander") { return n; }
        n = n.parent;
      }
      return null;
    },
    querySelector: function (sel) {
      if (sel === ".metric-detail-body") {
        if (!this._body) {
          this._body = makeNode("DIV", {});
          this._body.parent = this;
        }
        return this._body;
      }
      return null;
    }
  };
  if (attrs && attrs.id) { node.id = attrs.id; }
  if (tagName === "DETAILS") { node.open = false; }
  return node;
}

function makeContainer(id) {
  const node = makeNode(id.toUpperCase(), {});
  node._nodes = [];
  Object.defineProperty(node, "innerHTML", {
    get: function () { return this._html || ""; },
    set: function (html) {
      this._html = html;
      this._nodes = [];
      if (id === "aggregate") {
        const re = /<details class="metric-expander" id="([^"]*)"/g;
        let match = re.exec(html);
        while (match) {
          const details = makeNode("DETAILS", {
            "class": "metric-expander", id: decode(match[1])
          });
          details.parent = this;
          const summary = makeNode("SUMMARY", {"class": "metric-summary"});
          summary.parent = details;
          details._nodes = [summary];
          this._nodes.push(details, summary);
          match = re.exec(html);
        }
        return;
      }
      const rowRe = /<cds-table-row([^>]*)>([\s\S]*?)<\/cds-table-row>/g;
      let rm = rowRe.exec(html);
      while (rm) {
        const attrs = {};
        const runMatch = /data-run-id="([^"]*)"/.exec(rm[1]);
        if (runMatch) { attrs["data-run-id"] = decode(runMatch[1]); }
        const row = makeNode("CDS-TABLE-ROW", attrs);
        row.parent = this;
        this._nodes.push(row);
        const linkRe = /<a ([^>]*)>/g;
        let lm = linkRe.exec(rm[2]);
        while (lm) {
          const link = makeNode("A", {});
          const hrefMatch = /href="([^"]*)"/.exec(lm[1]);
          if (hrefMatch) { link._attrs.href = decode(hrefMatch[1]); }
          const repoMatch = /data-repo-id="([^"]*)"/.exec(lm[1]);
          if (repoMatch) { link._attrs["data-repo-id"] = decode(repoMatch[1]); }
          link.parent = row;
          this._nodes.push(link);
          lm = linkRe.exec(rm[2]);
        }
        rm = rowRe.exec(html);
      }
    }
  });
  node.contains = function (candidate) {
    let n = candidate;
    while (n) { if (n === this) { return true; } n = n.parent; }
    return false;
  };
  node.querySelectorAll = function (sel) {
    if (sel === "*") { return this._nodes.slice(); }
    if (sel === "details.metric-expander") {
      return this._nodes.filter(function (n) { return n.tagName === "DETAILS"; });
    }
    return [];
  };
  return node;
}

const containers = {
  "runs-body": makeContainer("runs-body"),
  "repo-stats-body": makeContainer("repo-stats-body"),
  "aggregate": makeContainer("aggregate"),
  "repo-options": makeContainer("repo-options")
};
const els = {};
let intervalFn = null;
const fetchCalls = [];
const replaceCalls = [];
const pending = [];
const deferred = mode === "sequence" || mode === "staleerror"
  || mode === "currenterror" || mode === "coalesce";

function rec(thread, subject, runId) {
  return {
    run_id: runId, thread_id: thread, repo: "api", source: "source",
    branch: "loop/fanout/a", step: "dev", status: "success",
    subject: subject, ts_start: "2026-12-01T00:00:00Z", ts_end: "",
    attempt_count: 1, verdict_summary: {}, run_dir: "/runs/" + runId
  };
}
const basePayload = {
  notice: "", repo_options: [],
  records: [rec("t1", "Run one", "r1")],
  metrics: { loop_health: { custom_metric: {
    availability: "available", value: 1, name: "custom_metric",
    provenance: "engine", basis: "" } } },
  repo_stats: { repos: [{ repo: "api", repo_id: "/repos/api", runs: 1,
    counts: { success: 1, failed: 0, interrupted: 0, running: 0,
      unreadable: 0 }, rates: { success: 100 }, wall_time_seconds: 10 }] }
};
const newPayload = {
  notice: "", repo_options: [], records: [rec("t2", "New run", "r2")],
  metrics: {}, repo_stats: { repos: [] }
};
const oldPayload = {
  notice: "", repo_options: [], records: [rec("t0", "Old run", "r0")],
  metrics: {}, repo_stats: { repos: [] }
};
const detailPayload = { run_id: "r1", notice: "", threads: [], artifacts: {} };

function response(body) {
  return { ok: true, json: function () { return Promise.resolve(body); } };
}

const sandbox = {
  window: {
    matchMedia: function () { return undefined; },
    localStorage: { getItem: function () { return null; },
      setItem: function () {} },
    addEventListener: function () {},
    setInterval: function (fn) { intervalFn = fn; return 1; }
  },
  document: {
    readyState: "complete",
    hidden: false,
    activeElement: null,
    addEventListener: function () {},
    getElementById: function (id) {
      if (id in containers) { return containers[id]; }
      if (!(id in els)) { els[id] = makeNode(id.toUpperCase(), {}); }
      return els[id];
    },
    querySelectorAll: function () { return []; },
    documentElement: { setAttribute: function () {} }
  },
  location: { pathname: pathname, search: search },
  history: { replaceState: function (s, t, url) { replaceCalls.push(url); } },
  fetch: function (url) {
    fetchCalls.push(url);
    if (!deferred) { return Promise.resolve(response(basePayload)); }
    return new Promise(function (resolve, reject) {
      pending.push({ url: url, resolve: resolve, reject: reject });
    });
  },
  URLSearchParams: URLSearchParams
};
vm.runInNewContext(source, sandbox);

function finish(extra) {
  extra.fetchCalls = fetchCalls;
  extra.replaceCalls = replaceCalls;
  process.stdout.write(JSON.stringify(extra));
}

function links(container) {
  return container._nodes.filter(function (n) { return n.tagName === "A"; });
}

if (mode === "sequence" || mode === "staleerror") {
  setTimeout(function () {
    els.since.value = "2026-12-02";
    els.since.fire("change");
    setTimeout(function () {
      pending[1].resolve(response(newPayload));
      setTimeout(function () {
        if (mode === "staleerror") {
          pending[0].reject(new Error("old failed"));
        } else {
          pending[0].resolve(response(oldPayload));
        }
        setTimeout(function () {
          finish({
            body: containers["runs-body"].innerHTML,
            notice: els["list-notice"] ? els["list-notice"].textContent : "",
            pendingCount: pending.length
          });
        }, 0);
      }, 0);
    }, 0);
  }, 0);
} else if (mode === "currenterror") {
  setTimeout(function () {
    pending[0].reject(new Error("current failed"));
    setTimeout(function () {
      intervalFn();
      finish({
        notice: els["list-notice"] ? els["list-notice"].textContent : "",
        pendingCount: pending.length
      });
    }, 0);
  }, 0);
} else if (mode === "coalesce") {
  setTimeout(function () {
    intervalFn();
    intervalFn();
    intervalFn();
    const during = fetchCalls.length;
    pending[0].resolve(response(basePayload));
    setTimeout(function () {
      const rendered = containers["runs-body"].innerHTML.indexOf("Run one") >= 0;
      intervalFn();
      finish({
        during: during,
        rendered: rendered,
        after: pending.length
      });
    }, 0);
  }, 0);
} else if (mode === "focus-row") {
  setTimeout(function () {
    const before = links(containers["runs-body"]);
    sandbox.document.activeElement = before[0];
    intervalFn();
    setTimeout(function () {
      const after = links(containers["runs-body"]);
      finish({ before: before.length, after: after.length,
        focused: after[0] && after[0].focusCalled === true,
        sameNode: after[0] === before[0] });
    }, 0);
  }, 0);
} else if (mode === "focus-expander") {
  setTimeout(function () {
    const details = containers["aggregate"]._nodes.filter(function (n) {
      return n.tagName === "DETAILS";
    })[0];
    details.open = true;
    const summary = details._nodes[0];
    sandbox.document.activeElement = summary;
    intervalFn();
    setTimeout(function () {
      const nodes = containers["aggregate"]._nodes.filter(function (n) {
        return n.tagName === "DETAILS";
      });
      const again = nodes[0];
      finish({
        found: Boolean(details && again),
        open: Boolean(again && again.open),
        focused: Boolean(again && again._nodes[0].focusCalled),
        filled: Boolean(again && again.querySelector(".metric-detail-body")
          .innerHTML.length)
      });
    }, 0);
  }, 0);
} else if (mode === "focus-repo") {
  setTimeout(function () {
    const before = links(containers["repo-stats-body"]);
    sandbox.document.activeElement = before[0];
    intervalFn();
    setTimeout(function () {
      const after = links(containers["repo-stats-body"]);
      finish({ before: before.length, after: after.length,
        focused: after[0] && after[0].focusCalled === true });
    }, 0);
  }, 0);
} else if (mode === "search") {
  setTimeout(function () {
    els.q.value = "needle";
    intervalFn();
    setTimeout(function () {
      finish({
        value: els.q.value,
        url: replaceCalls[replaceCalls.length - 1],
        fetch: fetchCalls[fetchCalls.length - 1]
      });
    }, 0);
  }, 0);
} else if (mode === "detail") {
  setTimeout(function () {
    const before = fetchCalls.length;
    intervalFn();
    setTimeout(function () {
      finish({ before: before, after: fetchCalls.length });
    }, 0);
  }, 0);
} else {
  finish({});
}
"""


def _boot_adv(tmp_path, mode, search="", pathname="/history"):
    driver = tmp_path / f"adv_{mode}.js"
    driver.write_text(ADV_DRIVER, encoding="utf-8")
    proc = subprocess.run(
        ["node", str(driver), str(RUNS_JS), mode, search, pathname],
        capture_output=True, text=True, check=False)
    assert proc.returncode == 0, f"node driver failed: {proc.stderr}"
    return json.loads(proc.stdout)


def test_stale_list_response_is_ignored(tmp_path):
    result = _boot_adv(tmp_path, "sequence")
    assert result["pendingCount"] == 2
    assert "New run" in result["body"]
    assert "Old run" not in result["body"]


def test_stale_list_error_is_ignored(tmp_path):
    result = _boot_adv(tmp_path, "staleerror")
    assert "New run" in result["body"]
    assert result["notice"] == ""


def test_current_list_error_clears_in_flight_and_next_poll_refetches(tmp_path):
    result = _boot_adv(tmp_path, "currenterror")
    assert result["notice"] == "failed to load runs"
    assert result["pendingCount"] == 2


def test_same_filter_poll_coalesces_in_flight_request(tmp_path):
    result = _boot_adv(tmp_path, "coalesce")
    assert result["during"] == 1, "identical in-flight polls started new fetches"
    assert result["rendered"] is True
    assert result["after"] == 2, "the next poll after a render did not refetch"


def test_slow_list_request_is_not_superseded_and_renders(tmp_path):
    result = _boot_adv(tmp_path, "coalesce")
    assert result["during"] == 1
    assert result["rendered"] is True


def test_list_poll_preserves_focused_row_link(tmp_path):
    result = _boot_adv(tmp_path, "focus-row")
    assert result["before"] == 1 and result["after"] == 1
    assert result["sameNode"] is False, "the row link was not rebuilt"
    assert result["focused"] is True


def test_list_poll_preserves_focused_metric_expander_summary(tmp_path):
    result = _boot_adv(tmp_path, "focus-expander")
    assert result["found"] is True
    assert result["open"] is True
    assert result["focused"] is True
    assert result["filled"] is True


def test_list_poll_preserves_open_metric_expander(tmp_path):
    result = _boot_adv(tmp_path, "focus-expander")
    assert result["open"] is True, "details-loop-health closed on rerender"
    assert result["filled"] is True, "detail body was not repopulated"


def test_list_poll_preserves_focused_repo_stats_view_link(tmp_path):
    result = _boot_adv(tmp_path, "focus-repo")
    assert result["before"] == 1 and result["after"] == 1
    assert result["focused"] is True


def test_list_poll_does_not_reset_search_input(tmp_path):
    result = _boot_adv(tmp_path, "search")
    assert result["value"] == "needle"


def test_list_poll_keeps_url_in_sync(tmp_path):
    result = _boot_adv(tmp_path, "search")
    assert "q=needle" in (result["url"] or "")
    assert "q=needle" in (result["fetch"] or "")


def test_detail_poll_does_not_fetch_or_reinitialize_charts(tmp_path):
    result = _boot_adv(tmp_path, "detail", pathname="/history/r1")
    assert result["before"] == 1
    assert result["after"] == 1, "the detail poll fetched again"
