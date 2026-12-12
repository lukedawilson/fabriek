"""Behavior of the live fanout landing page script.

The prod asset is an IIFE, so each scenario boots it in a node vm with a
recording DOM and a scripted fetch, then drives timers and visibility events
to pin polling, in-place row patching, links, badges, and error retention.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FANOUT_JS = ROOT / "src" / "fabriek" / "viz" / "assets" / "fanout.js"

pytestmark = pytest.mark.skipif(
    shutil.which("node") is None, reason="node required to exercise fanout.js"
)

DRIVER = r"""
"use strict";
const fs = require("fs");
const vm = require("vm");

const source = fs.readFileSync(process.argv[2], "utf8");
const scenario = process.argv[3];

function makeEl(tag) {
  const node = {
    tagName: String(tag).toUpperCase(),
    childNodes: [],
    parentNode: null,
    _text: "",
    _attrs: {},
    listeners: {},
    appendChild: function (child) {
      if (child.parentNode) { child.parentNode.removeChild(child); }
      this.childNodes.push(child);
      child.parentNode = this;
      return child;
    },
    removeChild: function (child) {
      const i = this.childNodes.indexOf(child);
      if (i >= 0) { this.childNodes.splice(i, 1); }
      child.parentNode = null;
    },
    insertBefore: function (child, ref) {
      if (child.parentNode) { child.parentNode.removeChild(child); }
      if (!ref) {
        this.childNodes.push(child);
      } else {
        const i = this.childNodes.indexOf(ref);
        if (i < 0) { this.childNodes.push(child); }
        else { this.childNodes.splice(i, 0, child); }
      }
      child.parentNode = this;
      return child;
    },
    setAttribute: function (k, v) { this._attrs[k] = String(v); },
    getAttribute: function (k) { return (k in this._attrs) ? this._attrs[k] : null; },
    addEventListener: function (type, fn) {
      (this.listeners[type] || (this.listeners[type] = [])).push(fn);
    },
    fire: function (type, event) {
      (this.listeners[type] || []).forEach(function (fn) {
        fn(event || { preventDefault: function () {} });
      });
    }
  };
  Object.defineProperty(node, "textContent", {
    get: function () { return node._text; },
    set: function (value) {
      node._text = value === null || value === undefined ? "" : String(value);
      node.childNodes.length = 0;
    }
  });
  return node;
}

const els = {};
const documentListeners = {};
const timers = {};
let nextTimer = 0;
let hidden = false;
const fetchCalls = [];
const responses = [];
const deferred = [];

function fetchStub(url) {
  fetchCalls.push(url);
  const next = responses.length ? responses.shift()
    : { ok: true, payload: snapshot("finished", []) };
  if (next.defer) {
    return new Promise(function (resolve, reject) {
      deferred.push({
        resolve: function (payload) {
          resolve({
            ok: true,
            status: 200,
            json: function () { return Promise.resolve(payload); }
          });
        },
        reject: function (message) { reject(new Error(message)); }
      });
    });
  }
  if (next.error) {
    return Promise.reject(new Error(next.error));
  }
  return Promise.resolve({
    ok: next.ok === undefined ? true : next.ok,
    status: next.status || 200,
    json: function () { return Promise.resolve(next.payload); }
  });
}

const sandbox = {
  window: {
    matchMedia: function () { return { matches: false }; },
    localStorage: { getItem: function () { return null; }, setItem: function () {} },
    setTimeout: function (fn, ms) {
      nextTimer += 1;
      timers[nextTimer] = { fn: fn, ms: ms, canceled: false, ran: false };
      return nextTimer;
    },
    clearTimeout: function (id) {
      if (timers[id]) { timers[id].canceled = true; }
    },
    addEventListener: function () {}
  },
  document: {
    hidden: false,
    documentElement: { setAttribute: function () {} },
    getElementById: function (id) {
      if (!(id in els)) { els[id] = makeEl(id); }
      return els[id];
    },
    createElement: function (tag) { return makeEl(tag); },
    querySelectorAll: function () { return []; },
    addEventListener: function (type, fn) {
      (documentListeners[type] || (documentListeners[type] = [])).push(fn);
    }
  },
  location: { pathname: "/fanout/fid", search: "" },
  fetch: fetchStub,
  decodeURIComponent: decodeURIComponent,
  Promise: Promise
};
let body = null;
function boot() {
  vm.runInNewContext(source, sandbox);
}

function snapshot(state, rows) {
  return {
    fanout_id: "fid",
    state: state,
    started_at: "2026-12-03T16:33:41+00:00",
    finished_at: state === "finished" ? "2026-12-03T16:34:00+00:00" : "",
    interrupted: false,
    summary: {
      repos: 2,
      runs: rows.filter(function (r) { return r.source !== "(resolving)"; }).length,
      passed: rows.filter(function (r) { return r.state === "passed"; }).length,
      failed: rows.filter(function (r) {
        return ["failed", "aborted", "skipped"].indexOf(r.state) >= 0;
      }).length,
      elapsed_seconds: 4
    },
    rows: rows
  };
}

function row(repo, source, state, live, label) {
  return {
    repo: repo,
    source: source,
    label: label || "",
    branch: "loop/fanout/" + source,
    state: state,
    age: "<1m",
    live: live || ""
  };
}

function rowWithStep(repo, source, state, step) {
  const r = row(repo, source, state);
  r.step = step;
  return r;
}

function flush() {
  return new Promise(function (resolve) { setImmediate(resolve); })
    .then(function () {
      return new Promise(function (resolve) { setImmediate(resolve); });
    });
}

function runTimers() {
  Object.keys(timers).forEach(function (key) {
    const timer = timers[key];
    if (!timer.canceled && !timer.ran) {
      timer.ran = true;
      timer.fn();
    }
  });
}

function pendingTimers() {
  return Object.keys(timers).filter(function (key) {
    const timer = timers[key];
    return !timer.canceled && !timer.ran;
  }).length;
}

function fireVisibility(isHidden) {
  hidden = isHidden;
  sandbox.document.hidden = isHidden;
  (documentListeners["visibilitychange"] || []).forEach(function (fn) { fn(); });
}

function cell(node, index) { return node._cells[index]; }
function child(node, index) { return node._cells[index].childNodes[0] || null; }

function rowSummary(node) {
  const stateSpan = child(node, 3);
  const liveAnchor = child(node, 5);
  const historyAnchor = child(node, 6);
  return {
    repo: cell(node, 0).textContent,
    source: cell(node, 1).textContent,
    branch: cell(node, 2).textContent,
    state: stateSpan ? stateSpan.textContent : cell(node, 3).textContent,
    stateClass: stateSpan ? stateSpan.getAttribute("class") : null,
    age: cell(node, 4).textContent,
    liveText: liveAnchor ? liveAnchor.textContent : cell(node, 5).textContent,
    liveHref: liveAnchor ? liveAnchor.getAttribute("href") : null,
    liveTarget: liveAnchor ? liveAnchor.getAttribute("target") : null,
    historyText: historyAnchor ? historyAnchor.textContent : cell(node, 6).textContent,
    historyHref: historyAnchor ? historyAnchor.getAttribute("href") : null
  };
}

function headerLinks() {
  return {
    analytics: els["analytics-link"].getAttribute("href")
  };
}

(async function main() {
  const out = { scenario: scenario };
  if (scenario === "render") {
    responses.push({ ok: true, payload: snapshot("running", [
      row("alpha", "(resolving)", "starting"),
      row("beta", "demo", "passed", "http://127.0.0.1:50201"),
      row("evil", "<b>x</b>", "failed")
    ]) });
    boot();
    await flush();
    body = els["fanout-body"];
    out.fetches = fetchCalls.length;
    out.url = fetchCalls[0];
    out.rows = body.childNodes.map(rowSummary);
    out.header = headerLinks();
    out.topState = els["fanout-state"].textContent;
    out.topClass = els["fanout-state"].getAttribute("class");
    out.summary = ["summary-repos", "summary-runs", "summary-passed",
                   "summary-failed"].map(function (id) {
      return els[id].textContent;
    });
    const evilCell = body.childNodes[2]._cells[1];
    out.evilText = evilCell.textContent;
    out.evilChildren = evilCell.childNodes.length;
  } else if (scenario === "poll") {
    responses.push({ ok: true, payload: snapshot("running", [
      row("alpha", "demo", "running", "http://x")
    ]) });
    responses.push({ ok: true, payload: snapshot("running", [
      row("alpha", "demo", "running", "http://x")
    ]) });
    responses.push({ ok: true, payload: snapshot("finished", [
      row("alpha", "demo", "passed", "http://x")
    ]) });
    boot();
    await flush();
    body = els["fanout-body"];
    out.url = fetchCalls[0];
    out.bootFetches = fetchCalls.length;
    out.pendingAfterBoot = pendingTimers();
    out.pollMs = timers[Object.keys(timers)[0]].ms;
    runTimers();
    await flush();
    out.afterFirstPoll = fetchCalls.length;
    runTimers();
    await flush();
    out.afterSecondPoll = fetchCalls.length;
    out.pendingAfterFinish = pendingTimers();
    runTimers();
    await flush();
    out.afterExtraTimers = fetchCalls.length;
  } else if (scenario === "patch") {
    responses.push({ ok: true, payload: snapshot("running", [
      row("alpha", "(resolving)", "starting"),
      row("beta", "demo", "starting")
    ]) });
    responses.push({ ok: true, payload: snapshot("running", [
      row("alpha", "plan-a", "starting"),
      row("beta", "demo", "running", "http://b")
    ]) });
    boot();
    await flush();
    body = els["fanout-body"];
    const alphaNode = body.childNodes[0];
    const betaNode = body.childNodes[1];
    runTimers();
    await flush();
    out.childCount = body.childNodes.length;
    out.sameAlphaNode = body.childNodes[0] === alphaNode;
    out.sameBetaNode = body.childNodes[1] === betaNode;
    out.rows = body.childNodes.map(rowSummary);
  } else if (scenario === "error") {
    responses.push({ ok: true, payload: snapshot("running", [
      row("alpha", "demo", "running", "http://x")
    ]) });
    responses.push({ error: "network down" });
    responses.push({ ok: true, payload: snapshot("finished", [
      row("alpha", "demo", "passed", "http://x")
    ]) });
    boot();
    await flush();
    body = els["fanout-body"];
    out.noticeAfterGood = els["fanout-notice"].textContent;
    runTimers();
    await flush();
    out.noticeAfterError = els["fanout-notice"].textContent;
    out.rowsAfterError = body.childNodes.length;
    runTimers();
    await flush();
    out.noticeAfterRecovery = els["fanout-notice"].textContent;
    out.stateAfterRecovery = els["fanout-state"].textContent;
  } else if (scenario === "visibility") {
    responses.push({ ok: true, payload: snapshot("running", [
      row("alpha", "demo", "running")
    ]) });
    responses.push({ ok: true, payload: snapshot("finished", [
      row("alpha", "demo", "passed")
    ]) });
    boot();
    await flush();
    body = els["fanout-body"];
    out.bootFetches = fetchCalls.length;
    fireVisibility(true);
    await flush();
    out.afterHidden = fetchCalls.length;
    fireVisibility(false);
    await flush();
    out.afterVisible = fetchCalls.length;
    fireVisibility(false);
    await flush();
    out.afterVisibleAgain = fetchCalls.length;
  } else if (scenario === "overlap") {
    responses.push({ defer: true });
    responses.push({ defer: true });
    responses.push({ defer: true });
    boot();
    await flush();
    out.bootFetches = fetchCalls.length;
    fireVisibility(false);
    await flush();
    fireVisibility(false);
    await flush();
    out.overlapFetches = fetchCalls.length;
    deferred[2].resolve(snapshot("finished", [
      row("alpha", "demo", "passed", "http://x")
    ]));
    await flush();
    body = els["fanout-body"];
    out.stateAfterFinished = els["fanout-state"].textContent;
    deferred[1].resolve(snapshot("running", [
      row("alpha", "demo", "running", "http://x")
    ]));
    await flush();
    out.stateAfterStaleSuccess = els["fanout-state"].textContent;
    out.rowStateAfterStaleSuccess =
      child(body.childNodes[0], 3).textContent;
    deferred[0].reject("network down");
    await flush();
    out.noticeAfterStaleError = els["fanout-notice"].textContent;
    out.pendingAfterStale = pendingTimers();
  } else if (scenario === "links") {
    responses.push({ ok: true, payload: snapshot("running", [
      row("alpha", "demo", "running", "http://a")
    ]) });
    responses.push({ ok: true, payload: snapshot("running", [
      row("alpha", "demo", "running", "http://a")
    ]) });
    responses.push({ ok: true, payload: snapshot("running", [
      row("alpha", "demo", "running", "http://b")
    ]) });
    responses.push({ ok: true, payload: snapshot("running", [
      row("alpha", "demo", "running", "")
    ]) });
    boot();
    await flush();
    body = els["fanout-body"];
    const firstAnchor = child(body.childNodes[0], 5);
    firstAnchor._focused = true;
    runTimers();
    await flush();
    const secondAnchor = child(body.childNodes[0], 5);
    out.sameAnchorAfterSamePoll = secondAnchor === firstAnchor;
    out.focusAfterSamePoll = firstAnchor._focused === true;
    out.hrefAfterSamePoll = secondAnchor.getAttribute("href");
    out.textAfterSamePoll = secondAnchor.textContent;
    runTimers();
    await flush();
    const thirdAnchor = child(body.childNodes[0], 5);
    out.sameAnchorAfterChangedHref = thirdAnchor === firstAnchor;
    out.hrefAfterChangedHref = thirdAnchor.getAttribute("href");
    runTimers();
    await flush();
    out.liveTextAfterEmpty = cell(body.childNodes[0], 5).textContent;
    out.liveChildrenAfterEmpty =
      cell(body.childNodes[0], 5).childNodes.length;
  } else if (scenario === "synthetic") {
    responses.push({ ok: true, payload: snapshot("finished", [
      row("alpha", "(resolving)", "starting"),
      row("beta", "(orchestrator)", "failed"),
      row("gamma", "demo", "passed")
    ]) });
    boot();
    await flush();
    body = els["fanout-body"];
    out.rows = body.childNodes.map(rowSummary);
  } else if (scenario === "steps") {
    responses.push({ ok: true, payload: snapshot("running", [
      rowWithStep("a", "s", "running", "check"),
      row("b", "s", "running"),
      rowWithStep("c", "s", "starting", "dev"),
      rowWithStep("d", "s", "passed", "dev"),
      row("e", "s", "pending"),
      row("f", "s", "passed", "", "Story f")
    ]) });
    boot();
    await flush();
    body = els["fanout-body"];
    out.rows = body.childNodes.map(rowSummary);
  } else if (scenario === "badges") {
    responses.push({ ok: true, payload: snapshot("running", [
      row("a", "s", "starting"),
      row("b", "s", "running"),
      row("c", "s", "passed"),
      row("d", "s", "failed"),
      row("e", "s", "aborted"),
      row("f", "s", "skipped")
    ]) });
    boot();
    await flush();
    body = els["fanout-body"];
    out.badges = body.childNodes.map(function (node) {
      return child(node, 3).getAttribute("class");
    });
  } else if (scenario === "metadata") {
    var metaSnap = snapshot("running", [
      row("alpha", "demo", "running", "http://a")
    ]);
    metaSnap.title = "Delivery";
    metaSnap.labels = { repos: "Stories" };
    metaSnap.hint = "";
    metaSnap.live_label = "phase";
    metaSnap.show_analytics = false;
    responses.push({ ok: true, payload: metaSnap });
    boot();
    await flush();
    body = els["fanout-body"];
    out.heading = els["fanout-heading"].textContent;
    out.docTitle = sandbox.document.title;
    out.metricRepos = els["metric-repos"].textContent;
    out.metricRuns = els["metric-runs"].textContent;
    out.metricPassed = els["metric-passed"].textContent;
    out.metricFailed = els["metric-failed"].textContent;
    out.hint = els["fanout-hint"].textContent;
    out.liveText = child(body.childNodes[0], 5).textContent;
    out.analyticsHeaderHidden = els["analytics-header"].hidden;
    out.analyticsLinkHidden = els["analytics-link"].hidden;
    out.analyticsCellHidden = cell(body.childNodes[0], 6).hidden;
  } else if (scenario === "defaults") {
    var hintNode = makeEl("p");
    hintNode.textContent = "Press ctrl+c in the terminal to stop the run and its live servers.";
    els["fanout-hint"] = hintNode;
    responses.push({ ok: true, payload: snapshot("running", [
      row("alpha", "demo", "running", "http://a")
    ]) });
    boot();
    await flush();
    body = els["fanout-body"];
    out.heading = els["fanout-heading"].textContent;
    out.docTitle = sandbox.document.title;
    out.metrics = ["metric-repos", "metric-runs", "metric-passed",
                   "metric-failed"].map(function (id) {
      return els[id].textContent;
    });
    out.hint = els["fanout-hint"].textContent;
    out.liveText = child(body.childNodes[0], 5).textContent;
    out.analyticsHeaderHidden = !!els["analytics-header"].hidden;
    out.analyticsLinkHidden = !!els["analytics-link"].hidden;
  }
  process.stdout.write(JSON.stringify(out));
})().catch(function (err) {
  console.error(err && err.stack ? err.stack : String(err));
  process.exit(1);
});
"""


@pytest.fixture
def boot(tmp_path):
    driver = tmp_path / "driver.js"
    driver.write_text(DRIVER, encoding="utf-8")

    def _run(scenario: str):
        proc = subprocess.run(
            ["node", str(driver), str(FANOUT_JS), scenario],
            capture_output=True, text=True, check=False, timeout=30,
        )
        assert proc.returncode == 0, f"node driver failed: {proc.stderr}"
        return json.loads(proc.stdout)

    return _run


def test_first_fetch_is_immediate_and_polls_every_second(boot):
    out = boot("poll")
    assert out["bootFetches"] == 1
    assert out["url"] == "/fanout/fid/data"
    assert out["pendingAfterBoot"] == 1
    assert out["pollMs"] == 1000
    assert out["afterFirstPoll"] == 2
    assert out["afterSecondPoll"] == 3
    assert out["pendingAfterFinish"] == 0
    assert out["afterExtraTimers"] == 3


def test_rows_links_badges_and_summary(boot):
    out = boot("render")
    assert out["fetches"] == 1
    assert out["url"] == "/fanout/fid/data"
    assert out["header"] == {"analytics": "/history?fanout=fid"}
    assert out["topState"] == "running"
    assert out["topClass"] == "badge status-running"
    assert out["summary"] == ["2", "2", "1", "1"]

    alpha, beta, _evil = out["rows"]
    assert alpha["repo"] == "alpha"
    assert alpha["source"] == "(resolving)"
    assert alpha["historyText"] == "-"
    assert alpha["historyHref"] is None
    assert alpha["liveText"] == "-"

    assert beta["source"] == "demo"
    assert beta["state"] == "passed"
    assert beta["stateClass"] == "badge status-success"
    assert beta["liveText"] == "graph"
    assert beta["liveHref"] == "http://127.0.0.1:50201"
    assert beta["liveTarget"] is None
    assert beta["historyText"] == "analytics"
    assert beta["historyHref"] == "/history?fanout=fid&q=demo"

    assert out["evilText"] == "<b>x</b>"
    assert out["evilChildren"] == 0


def test_state_badges_map_to_existing_classes(boot):
    out = boot("badges")
    assert out["badges"] == [
        "badge status-running",
        "badge status-running",
        "badge status-success",
        "badge status-failed",
        "badge status-failed",
        "badge status-interrupted",
    ]


def test_rows_patch_in_place_and_placeholder_keeps_order(boot):
    out = boot("patch")
    assert out["childCount"] == 2
    assert out["sameAlphaNode"] is True
    assert out["sameBetaNode"] is True
    assert [row["source"] for row in out["rows"]] == ["plan-a", "demo"]
    assert out["rows"][1]["state"] == "running"
    assert out["rows"][1]["liveHref"] == "http://b"
    assert out["rows"][0]["historyHref"] == "/history?fanout=fid&q=plan-a"


def test_transient_error_keeps_rows_and_clears_on_recovery(boot):
    out = boot("error")
    assert out["noticeAfterGood"] == ""
    assert "network down" in out["noticeAfterError"]
    assert out["rowsAfterError"] == 1
    assert out["noticeAfterRecovery"] == ""
    assert out["stateAfterRecovery"] == "finished"


def test_visibility_refetch_only_when_visible(boot):
    out = boot("visibility")
    assert out["bootFetches"] == 1
    assert out["afterHidden"] == 1
    assert out["afterVisible"] == 2
    assert out["afterVisibleAgain"] == 2


def test_link_anchor_survives_a_poll_and_keeps_focus(boot):
    out = boot("links")
    assert out["sameAnchorAfterSamePoll"] is True
    assert out["focusAfterSamePoll"] is True
    assert out["hrefAfterSamePoll"] == "http://a"
    assert out["textAfterSamePoll"] == "graph"
    assert out["sameAnchorAfterChangedHref"] is True
    assert out["hrefAfterChangedHref"] == "http://b"
    assert out["liveTextAfterEmpty"] == "-"
    assert out["liveChildrenAfterEmpty"] == 0


def test_newer_finished_snapshot_wins_over_overlapping_poll(boot):
    out = boot("overlap")
    assert out["bootFetches"] == 1
    assert out["overlapFetches"] == 3
    assert out["stateAfterFinished"] == "finished"
    assert out["stateAfterStaleSuccess"] == "finished"
    assert out["rowStateAfterStaleSuccess"] == "passed"
    assert out["noticeAfterStaleError"] == ""
    assert out["pendingAfterStale"] == 0


def test_synthetic_rows_have_no_source_query(boot):
    out = boot("synthetic")
    resolving, orchestrator, real = out["rows"]
    assert resolving["historyText"] == "-"
    assert resolving["historyHref"] is None
    assert orchestrator["historyText"] == "analytics"
    assert orchestrator["historyHref"] == "/history?fanout=fid"
    assert real["historyHref"] == "/history?fanout=fid&q=demo"


def test_running_state_shows_step_and_ignores_it_otherwise(boot):
    rows = boot("steps")["rows"]
    assert rows[0]["state"] == "check"
    assert rows[0]["stateClass"] == "badge status-running"
    assert rows[1]["state"] == "running"
    assert rows[2]["state"] == "starting"
    assert rows[3]["state"] == "passed"
    assert rows[3]["stateClass"] == "badge status-success"


def test_pending_rows_and_labels(boot):
    rows = boot("steps")["rows"]
    assert rows[4]["state"] == "pending"
    assert rows[4]["stateClass"] == "badge status-pending"
    assert rows[5]["repo"] == "Story f"
    assert rows[5]["source"] == "s"


def test_metadata_parameterizes_the_page(boot):
    out = boot("metadata")
    assert out["heading"] == "Delivery"
    assert out["docTitle"] == "Delivery"
    assert out["metricRepos"] == "Stories"
    assert out["metricRuns"] == "Runs"
    assert out["metricPassed"] == "Passed"
    assert out["metricFailed"] == "Failed"
    assert out["hint"] == ""
    assert out["liveText"] == "phase"
    assert out["analyticsHeaderHidden"] is True
    assert out["analyticsLinkHidden"] is True
    assert out["analyticsCellHidden"] is True


def test_defaults_keep_the_existing_page(boot):
    out = boot("defaults")
    assert out["heading"] == "Live fid"
    assert out["docTitle"] == "Live fid"
    assert out["metrics"] == ["Repos", "Runs", "Passed", "Failed"]
    assert out["hint"] == (
        "Press ctrl+c in the terminal to stop the run and its live servers.")
    assert out["liveText"] == "graph"
    assert out["analyticsHeaderHidden"] is False
    assert out["analyticsLinkHidden"] is False
