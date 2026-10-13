"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const source = fs.readFileSync(
  path.join(__dirname, "..", "app", "static", "company.js"),
  "utf8",
);

function response(data, { ok = true, status = 200, jsonError = null } = {}) {
  return {
    ok,
    status,
    async json() {
      if (jsonError) throw jsonError;
      return data;
    },
  };
}

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((resolvePromise, rejectPromise) => {
    resolve = resolvePromise;
    reject = rejectPromise;
  });
  return { promise, resolve, reject };
}

function sequence(...results) {
  return async () => {
    assert.ok(results.length, "unexpected fetch");
    const result = results.shift();
    if (result instanceof Error) throw result;
    return result;
  };
}

function eventTarget(initial = {}) {
  const listeners = new Map();
  return {
    ...initial,
    addEventListener(type, listener) {
      const current = listeners.get(type) || [];
      current.push(listener);
      listeners.set(type, current);
    },
    async dispatch(type, event = {}) {
      return Promise.all((listeners.get(type) || []).map((listener) => listener(event)));
    },
  };
}

function loadCompanyScript(fetchImplementation) {
  const errorClasses = new Set();
  const analysisSection = { dataset: { companyId: "42" } };
  const generateButton = eventTarget({ disabled: false });
  const statusNode = {
    textContent: "",
    classList: {
      toggle(name, enabled) {
        if (enabled) errorClasses.add(name);
        else errorClasses.delete(name);
      },
      contains(name) {
        return errorClasses.has(name);
      },
    },
  };
  const meta = { content: "csrf-from-meta" };
  const window = eventTarget();
  const location = {
    reloadCalls: 0,
    reload() {
      this.reloadCalls += 1;
    },
  };
  const fetchCalls = [];
  const timers = [];
  let nextTimerId = 1;

  function setTimeoutFake(callback, delay) {
    const timer = { id: nextTimerId, callback, delay, cancelled: false };
    nextTimerId += 1;
    timers.push(timer);
    return timer.id;
  }

  function clearTimeoutFake(timerId) {
    const timer = timers.find((candidate) => candidate.id === timerId);
    if (timer) timer.cancelled = true;
  }

  async function fetch(url, options = {}) {
    fetchCalls.push({ url, options });
    return fetchImplementation(url, options, fetchCalls.length);
  }

  const document = {
    querySelector(selector) {
      return {
        ".ai-analysis-section": analysisSection,
        "#generate-ai-analysis": generateButton,
        "#ai-analysis-status": statusNode,
        'meta[name="csrf-token"]': meta,
      }[selector] || null;
    },
  };

  vm.runInNewContext(source, {
    AbortController,
    DOMException,
    Error,
    Promise,
    TypeError,
    clearTimeout: clearTimeoutFake,
    document,
    fetch,
    location,
    setTimeout: setTimeoutFake,
    window,
  }, { filename: "company.js" });

  return {
    activeTimers() {
      return timers.filter((timer) => !timer.cancelled);
    },
    async clickGenerate() {
      await generateButton.dispatch("click");
    },
    errorClasses,
    fetchCalls,
    generateButton,
    location,
    async nextTimer() {
      let timer;
      while ((timer = timers.shift()) && timer.cancelled) {}
      assert.ok(timer, "expected a scheduled poll");
      await timer.callback();
      return timer;
    },
    statusNode,
    window,
  };
}

test("posts with CSRF then reloads after a succeeded run", async () => {
  const harness = loadCompanyScript(sequence(
    response({ id: 7, status: "queued" }),
    response({ id: 7, status: "succeeded", error_message: "" }),
  ));

  await harness.clickGenerate();

  assert.equal(harness.fetchCalls[0].url, "/api/companies/42/ai-analysis");
  assert.equal(harness.fetchCalls[0].options.method, "POST");
  assert.equal(
    harness.fetchCalls[0].options.headers["X-CSRF-Token"],
    "csrf-from-meta",
  );
  assert.equal(harness.generateButton.disabled, true);
  assert.equal(harness.activeTimers()[0].delay, 1000);

  await harness.nextTimer();

  assert.equal(harness.fetchCalls[1].url, "/api/ai-analysis-runs/7");
  assert.equal(harness.location.reloadCalls, 1);
});

test("shows the public failed-run message without replacing page content", async () => {
  const harness = loadCompanyScript(sequence(
    response({ id: 8, status: "queued" }),
    response({ id: 8, status: "failed", error_message: "公开失败原因" }),
  ));

  await harness.clickGenerate();
  await harness.nextTimer();

  assert.equal(harness.statusNode.textContent, "公开失败原因");
  assert.equal(harness.generateButton.disabled, false);
  assert.equal(harness.errorClasses.has("error"), true);
  assert.equal(harness.activeTimers().length, 0);
});

test("shows an HTTP error and stops polling", async () => {
  const harness = loadCompanyScript(sequence(
    response({ error: "请求额度不足" }, { ok: false, status: 429 }),
  ));

  await harness.clickGenerate();

  assert.equal(harness.statusNode.textContent, "请求额度不足");
  assert.equal(harness.generateButton.disabled, false);
  assert.equal(harness.activeTimers().length, 0);
});

test("shows a clear error for a non-JSON response", async () => {
  const harness = loadCompanyScript(sequence(
    response(null, { jsonError: new SyntaxError("invalid JSON") }),
  ));

  await harness.clickGenerate();

  assert.equal(harness.statusNode.textContent, "服务器返回了无法识别的数据，请稍后重试。");
  assert.equal(harness.generateButton.disabled, false);
});

test("shows a clear error for a network failure", async () => {
  const harness = loadCompanyScript(sequence(new TypeError("Failed to fetch")));

  await harness.clickGenerate();

  assert.equal(harness.statusNode.textContent, "网络连接失败，请检查连接后重试。");
  assert.equal(harness.generateButton.disabled, false);
});

test("stops on an unknown run status", async () => {
  const harness = loadCompanyScript(sequence(
    response({ id: 9, status: "queued" }),
    response({ id: 9, status: "unexpected", error_message: "" }),
  ));

  await harness.clickGenerate();
  await harness.nextTimer();

  assert.equal(harness.statusNode.textContent, "AI 分析返回了未知状态，请重新生成。");
  assert.equal(harness.generateButton.disabled, false);
  assert.equal(harness.activeTimers().length, 0);
});

test("double click creates only one run", async () => {
  const pending = deferred();
  const harness = loadCompanyScript(() => pending.promise);

  const firstClick = harness.clickGenerate();
  const secondClick = harness.clickGenerate();
  await Promise.resolve();

  assert.equal(harness.fetchCalls.length, 1);
  pending.resolve(response({ id: 10, status: "queued" }));
  await Promise.all([firstClick, secondClick]);
  assert.equal(harness.activeTimers().length, 1);
});

test("does not start a parallel poll while the current poll is pending", async () => {
  const pendingPoll = deferred();
  const harness = loadCompanyScript(sequence(
    response({ id: 11, status: "queued" }),
    pendingPoll.promise,
  ));

  await harness.clickGenerate();
  const currentPoll = harness.nextTimer();
  await Promise.resolve();

  assert.equal(harness.fetchCalls.length, 2);
  assert.equal(harness.activeTimers().length, 0);
  pendingPoll.resolve(response({ id: 11, status: "running", error_message: "" }));
  await currentPoll;
  assert.equal(harness.activeTimers().length, 1);
  assert.equal(harness.activeTimers()[0].delay, 1000);
});

test("pagehide aborts an in-flight request and cancels polling", async () => {
  let requestSignal;
  const harness = loadCompanyScript((_url, options) => {
    requestSignal = options.signal;
    return new Promise((_resolve, reject) => {
      requestSignal.addEventListener("abort", () => {
        reject(new DOMException("Aborted", "AbortError"));
      });
    });
  });

  const click = harness.clickGenerate();
  await Promise.resolve();
  await harness.window.dispatch("pagehide");
  await click;

  assert.equal(requestSignal.aborted, true);
  assert.equal(harness.activeTimers().length, 0);
});

test("BFCache pageshow reloads a page that was stopped by pagehide", async () => {
  const harness = loadCompanyScript(sequence());

  await harness.window.dispatch("pagehide", { persisted: true });
  await harness.window.dispatch("pageshow", { persisted: true });

  assert.equal(harness.location.reloadCalls, 1);
});
