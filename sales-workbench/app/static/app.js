const form = document.querySelector("#company-search-form");

if (form) {
  const queryInput = document.querySelector("#company-query");
  const refreshInput = document.querySelector("#force-refresh");
  const panel = document.querySelector("#query-panel");
  const statusNode = document.querySelector("#query-status");
  const messageNode = document.querySelector("#query-message");
  const actionsNode = document.querySelector("#query-actions");
  const candidatePanel = document.querySelector("#candidate-panel");
  const candidateList = document.querySelector("#candidate-list");
  const csrfToken = document.querySelector('meta[name="csrf-token"]').content;
  let currentQueryId = null;
  let pollTimer = null;

  const initialQuery = new URLSearchParams(location.search).get("query");
  if (initialQuery) queryInput.value = initialQuery;

  function setStatus(label, message = "") {
    panel.hidden = false;
    statusNode.textContent = label;
    messageNode.textContent = message;
  }

  function actionButton(label, handler, primary = false) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = primary ? "primary-button" : "secondary-button";
    button.textContent = label;
    button.addEventListener("click", handler);
    return button;
  }

  async function api(url, options = {}) {
    const { headers = {}, ...requestOptions } = options;
    const response = await fetch(url, {
      ...requestOptions,
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": csrfToken,
        ...headers,
      },
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "请求失败");
    return data;
  }

  function renderCandidates(candidates) {
    candidateList.replaceChildren();
    candidates.forEach((candidate, index) => {
      const row = document.createElement("tr");
      [candidate.name, candidate.status || "暂无", candidate.legal_representative || "暂无", candidate.region || "暂无"].forEach((value) => {
        const cell = document.createElement("td");
        cell.textContent = value;
        row.append(cell);
      });
      const actionCell = document.createElement("td");
      actionCell.append(actionButton("选择", () => chooseCandidate(index), true));
      row.append(actionCell);
      candidateList.append(row);
    });
    candidatePanel.hidden = false;
  }

  async function chooseCandidate(index) {
    candidatePanel.hidden = true;
    setStatus("正在读取详情", "已确认企业，正在整理工商信息。");
    await api(`/api/queries/${currentQueryId}/select`, {
      method: "POST",
      body: JSON.stringify({ candidate_index: index }),
    });
    schedulePoll();
  }

  async function retry() {
    actionsNode.replaceChildren();
    setStatus("重新查询", "正在重新连接企业信息页面。");
    await api(`/api/queries/${currentQueryId}/retry`, { method: "POST", body: "{}" });
    schedulePoll();
  }

  async function openLogin() {
    await api("/api/login", { method: "POST", body: "{}" });
    actionsNode.replaceChildren(actionButton("登录完成后重试", retry, true));
    setStatus("等待登录", "请在打开的浏览器中完成登录或验证，然后返回此处重试。");
  }

  function schedulePoll() {
    clearTimeout(pollTimer);
    pollTimer = setTimeout(poll, 1000);
  }

  async function poll() {
    try {
      const job = await api(`/api/queries/${currentQueryId}`);
      actionsNode.replaceChildren();
      candidatePanel.hidden = true;
      if (["queued", "running"].includes(job.status)) {
        setStatus("查询中", "正在匹配企业并读取详情，请稍候。");
        schedulePoll();
      } else if (job.status === "awaiting_choice") {
        setStatus("需要确认", `找到 ${job.candidates.length} 家匹配企业。`);
        renderCandidates(job.candidates);
      } else if (job.status === "succeeded") {
        setStatus("查询完成", "正在打开客户档案。");
        location.assign(`/companies/${job.company_id}`);
      } else if (job.status === "needs_login") {
        setStatus("需要登录", job.error_message);
        actionsNode.append(actionButton("打开登录页面", openLogin, true));
      } else {
        setStatus(job.status === "no_match" ? "没有匹配" : "查询失败", job.error_message);
        actionsNode.append(actionButton("重新查询", retry, true));
      }
    } catch (error) {
      setStatus("连接失败", error.message);
      actionsNode.replaceChildren(actionButton("重试", poll, true));
    }
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    actionsNode.replaceChildren();
    candidatePanel.hidden = true;
    setStatus("提交查询", "正在创建本地查询任务。");
    try {
      const job = await api("/api/queries", {
        method: "POST",
        body: JSON.stringify({ query: queryInput.value, force_refresh: refreshInput.checked }),
      });
      currentQueryId = job.id;
      schedulePoll();
    } catch (error) {
      setStatus("提交失败", error.message);
    }
  });
}
