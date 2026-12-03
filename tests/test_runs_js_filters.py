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


def test_stats_header_link_carries_repo_and_fanout(boot_stats_href):
    assert boot_stats_href["hasLink"]
    href = boot_stats_href["href"]
    assert href.startswith("/stats?")
    query = _query(href)
    assert "repo=%2Frepos%2Fapi" in query
    assert "repo=%2Frepos%2Fweb" in query
    assert "fanout=fid" in query
    assert "status=" not in query
    assert "q=" not in query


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
