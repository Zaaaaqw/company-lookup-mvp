const analysisSection = document.querySelector(".ai-analysis-section");

if (analysisSection) {
  const generateButton = document.querySelector("#generate-ai-analysis");
  const statusNode = document.querySelector("#ai-analysis-status");
  const csrfToken = document.querySelector('meta[name="csrf-token"]').content;
  const companyId = analysisSection.dataset.companyId;
  let pollTimer = null;
  let requestController = null;
  let running = false;
  let leaving = false;

  function setStatus(message, isError = false) {
    statusNode.textContent = message;
    statusNode.classList.toggle("error", isError);
  }

  function stopPolling() {
    clearTimeout(pollTimer);
    pollTimer = null;
    running = false;
    generateButton.disabled = false;
  }

  async function requestJson(url, options = {}) {
    const response = await fetch(url, {
      ...options,
      signal: requestController.signal,
    });
    let data;
    try {
      data = await response.json();
    } catch (_error) {
      throw new Error(
        response.ok
          ? "服务器返回了无法识别的数据，请稍后重试。"
          : `请求失败（${response.status}），请稍后重试。`,
      );
    }
    if (!response.ok) {
      throw new Error(data.error || data.error_message || `请求失败（${response.status}），请稍后重试。`);
    }
    return data;
  }

  function handleRequestError(error) {
    if (leaving && error.name === "AbortError") return;
    stopPolling();
    const message = error instanceof TypeError
      ? "网络连接失败，请检查连接后重试。"
      : error.message || "请求失败，请稍后重试。";
    setStatus(message, true);
  }

  function schedulePoll(runId) {
    if (leaving || !running) return;
    clearTimeout(pollTimer);
    pollTimer = setTimeout(() => pollRun(runId), 1000);
  }

  async function pollRun(runId) {
    if (leaving || !running) return;
    try {
      const run = await requestJson(`/api/ai-analysis-runs/${runId}`);
      if (run.status === "succeeded") {
        stopPolling();
        location.reload();
      } else if (run.status === "failed") {
        stopPolling();
        setStatus(run.error_message || "AI 分析失败，请稍后重试。", true);
      } else if (["queued", "running"].includes(run.status)) {
        setStatus(run.status === "queued" ? "AI 分析已排队，请稍候。" : "AI 正在分析企业资料，请稍候。");
        schedulePoll(runId);
      } else {
        stopPolling();
        setStatus("AI 分析返回了未知状态，请重新生成。", true);
      }
    } catch (error) {
      handleRequestError(error);
    }
  }

  generateButton.addEventListener("click", async () => {
    if (running || leaving) return;
    running = true;
    generateButton.disabled = true;
    requestController = new AbortController();
    setStatus("正在创建 AI 分析任务，请稍候。");
    try {
      const run = await requestJson(`/api/companies/${companyId}/ai-analysis`, {
        method: "POST",
        headers: { "X-CSRF-Token": csrfToken },
      });
      schedulePoll(run.id);
    } catch (error) {
      handleRequestError(error);
    }
  });

  window.addEventListener("pagehide", () => {
    leaving = true;
    clearTimeout(pollTimer);
    if (requestController) requestController.abort();
  });

  window.addEventListener("pageshow", (event) => {
    if (event.persisted) location.reload();
  });
}
