"""Behaviour checks for the stats page asset.

The prod asset is an IIFE, so each test boots it in a node vm with a
recording DOM stub. The stub provides the window radios, repo checkbox
container, URL history, and a fetch whose responses are resolved by the
test so stale-request and refresh behaviour can be observed.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
STATS_JS = ROOT / "src" / "fabriek" / "viz" / "assets" / "stats.js"

pytestmark = pytest.mark.skipif(
    shutil.which("node") is None, reason="node required to exercise stats.js"
)

DRIVER = r"""
"use strict";
const fs = require("fs");
const vm = require("vm");

const source = fs.readFileSync(process.argv[2], "utf8");
const mode = process.argv[3];
const search = process.argv[4] || "";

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
const windowRadios = ["7", "30", "90", "custom"].map(function (value) {
  const radio = makeEl("win-" + value);
  radio.value = value;
  return radio;
});

const payload = {
  notice: "",
  repo_options: [{ id: "/repos/api", repo: "api" }],
  stats: { repos: [] }
};
const newPayload = {
  notice: "",
  repo_options: [{ id: "/repos/new", repo: "new" }],
  stats: { repos: [
    { repo: "new", repo_id: "/repos/new", runs: 1,
      counts: { success: 1, failed: 0, interrupted: 0, running: 0, unreadable: 0 },
      rates: { success: 100, failed: 0, interrupted: 0, running: 0, unreadable: 0 },
      wall_time_seconds: 10, runs_per_day: { "2026-12-01": 1 } }
  ] }
};
const oldPayload = {
  notice: "",
  repo_options: [{ id: "/repos/old", repo: "old" }],
  stats: { repos: [
    { repo: "old", repo_id: "/repos/old", runs: 9,
      counts: { success: 9, failed: 0, interrupted: 0, running: 0, unreadable: 0 },
      rates: { success: 100, failed: 0, interrupted: 0, running: 0, unreadable: 0 },
      wall_time_seconds: 90, runs_per_day: { "2026-11-01": 9 } }
  ] }
};
const chartPayload = {
  notice: "",
  repo_options: [],
  stats: { repos: [
    { repo: "api", repo_id: "/repos/api", runs: 2,
      counts: { success: 2, failed: 0, interrupted: 0, running: 0, unreadable: 0 },
      rates: { success: 100, failed: 0, interrupted: 0, running: 0, unreadable: 0 },
      wall_time_seconds: 20,
      runs_per_day: { "2026-12-01": 1, "2026-12-03": 1 } }
  ] }
};
const checkboxPayload = {
  notice: "",
  repo_options: [
    { id: "/repos/api", repo: "api" },
    { id: "/repos/web", repo: "web" }
  ],
  stats: { repos: [] }
};

const fetchCalls = [];
const replaceCalls = [];
const pending = [];
let capturedOption = null;
const deferred = mode === "stale" || mode === "staleerror";

function response(body) {
  return { ok: true, json: function () { return Promise.resolve(body); } };
}

function payloadFor(url) {
  if (mode === "chart") { return chartPayload; }
  if (mode === "checkbox") { return checkboxPayload; }
  return payload;
}

const sandbox = {
  window: {
    matchMedia: function () { return undefined; },
    localStorage: { getItem: function () { return null; }, setItem: function () {} },
    addEventListener: function () {}
  },
  document: {
    readyState: "complete",
    hidden: false,
    addEventListener: function () {},
    getElementById: function (id) {
      if (id === "repo-options") { return repoContainer; }
      if (!(id in els)) { els[id] = makeEl(id); }
      return els[id];
    },
    querySelectorAll: function (sel) {
      if (String(sel).indexOf("window") !== -1) { return windowRadios; }
      return [];
    },
    documentElement: { setAttribute: function () {} }
  },
  location: { pathname: "/stats", search: search },
  history: { replaceState: function (state, title, url) { replaceCalls.push(url); } },
  fetch: function (url) {
    fetchCalls.push(url);
    if (!deferred) { return Promise.resolve(response(payloadFor(url))); }
    return new Promise(function (resolve, reject) {
      pending.push({ url: url, resolve: resolve, reject: reject });
    });
  },
  getComputedStyle: function () {
    return { getPropertyValue: function () { return ""; } };
  },
  echarts: {
    init: function () {
      return {
        setOption: function (option) { capturedOption = option; },
        resize: function () {},
        dispose: function () {}
      };
    }
  },
  URLSearchParams
};
vm.runInNewContext(source, sandbox);

function selectWindow(value) {
  windowRadios.forEach(function (radio) {
    radio.checked = radio.value === value;
  });
}

function finish(extra) {
  extra.replaceCalls = replaceCalls;
  extra.fetchCalls = fetchCalls;
  process.stdout.write(JSON.stringify(extra));
}

if (mode === "checkbox") {
  setTimeout(function () {
    const before = repoContainer.children();
    const saved = before[0];
    saved._focused = true;
    els.since.value = "2026-11-02";
    els.since.fire("change");
    setTimeout(function () {
      const after = repoContainer.children();
      finish({
        bootBoxes: before.length,
        afterBoxes: after.length,
        sameNode: after[0] === saved,
        stillFocused: saved._focused === true
      });
    }, 0);
  }, 0);
} else if (mode === "stale" || mode === "staleerror") {
  setTimeout(function () {
    els.since.value = "2026-11-02";
    els.since.fire("change");
    setTimeout(function () {
      pending[1].resolve(response(newPayload));
      setTimeout(function () {
        if (mode === "staleerror") {
          pending[0].reject(new Error("old request failed"));
        } else {
          pending[0].resolve(response(oldPayload));
        }
        setTimeout(function () {
          finish({
            body: els["stats-body"] ? els["stats-body"].innerHTML : "",
            notice: els["stats-notice"] ? els["stats-notice"].textContent : "",
            pendingCount: pending.length
          });
        }, 0);
      }, 0);
    }, 0);
  }, 0);
} else if (mode === "chart") {
  setTimeout(function () {
    finish({
      categories: capturedOption && capturedOption.xAxis
        ? capturedOption.xAxis.data : null
    });
  }, 0);
} else if (mode === "preset") {
  selectWindow("7");
  const radio = windowRadios.find(function (item) { return item.value === "7"; });
  radio.fire("change");
  finish({});
} else if (mode === "custom-date") {
  els.since.value = "2026-11-01";
  els.since.fire("change");
  finish({});
} else {
  finish({});
}
"""


def _boot(tmp_path, mode, search=""):
    driver = tmp_path / f"stats_{mode}.js"
    driver.write_text(DRIVER, encoding="utf-8")
    proc = subprocess.run(
        ["node", str(driver), str(STATS_JS), mode, search],
        capture_output=True, text=True, check=False)
    assert proc.returncode == 0, f"node driver failed: {proc.stderr}"
    return json.loads(proc.stdout)


def _query(url):
    return url.split("?", 1)[1] if "?" in url else ""


def _date(value):
    from datetime import date
    return date.fromisoformat(value)


def test_seven_day_preset_spans_exactly_seven_days(tmp_path):
    result = _boot(tmp_path, "preset")
    query = _query(result["replaceCalls"][-1])
    params = dict(part.split("=", 1) for part in query.split("&") if "=" in part)
    assert params["window"] == "7"
    assert (_date(params["until"]) - _date(params["since"])).days == 7


def test_preset_is_serialized_in_the_url(tmp_path):
    result = _boot(tmp_path, "preset")
    assert "window=7" in _query(result["replaceCalls"][-1])
    assert "window=7" in result["fetchCalls"][-1]


def test_editing_a_date_selects_custom_before_loading(tmp_path):
    result = _boot(tmp_path, "custom-date", "?window=30")
    query = _query(result["replaceCalls"][-1])
    assert "window=custom" in query
    assert "since=2026-11-01" in query


def test_chart_axis_zero_fills_idle_days(tmp_path):
    result = _boot(tmp_path, "chart",
                   "?window=custom&since=2026-12-01&until=2026-12-04")
    assert result["categories"] == ["2026-12-01", "2026-12-02",
                                    "2026-12-03"]


def test_stale_response_does_not_replace_newer_payload(tmp_path):
    result = _boot(tmp_path, "stale", "?window=custom&since=2026-11-01")
    assert result["pendingCount"] == 2
    assert ">new<" in result["body"]
    assert ">old<" not in result["body"]


def test_stale_error_does_not_replace_newer_notice(tmp_path):
    result = _boot(tmp_path, "staleerror", "?window=custom&since=2026-11-01")
    assert ">new<" in result["body"]
    assert result["notice"] == ""


def test_repo_checkboxes_survive_an_unchanged_reload(tmp_path):
    result = _boot(tmp_path, "checkbox", "?window=custom&since=2026-11-01")
    assert result["bootBoxes"] == 2
    assert result["afterBoxes"] == 2
    assert result["sameNode"], "the checkbox node was rebuilt on reload"
    assert result["stillFocused"], "focus state was lost on reload"
