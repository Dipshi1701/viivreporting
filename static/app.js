const PAGE_SIZE = 25;

const elements = {
  environment: document.querySelector("#environment-filter"),
  status: document.querySelector("#status-message"),
  pageLoader: document.querySelector("#page-loader"),
  sessionsMetric: document.querySelector("#metric-sessions"),
  queriesMetric: document.querySelector("#metric-queries"),
  developmentMetric: document.querySelector("#metric-development"),
  productionMetric: document.querySelector("#metric-production"),
  sessionsBody: document.querySelector("#sessions-body"),
  questionsBody: document.querySelector("#questions-body"),
  sessionCount: document.querySelector("#session-count"),
  queryCount: document.querySelector("#query-count"),
  sessionsEmpty: document.querySelector("#sessions-empty"),
  questionsEmpty: document.querySelector("#questions-empty"),
  pageLabel: document.querySelector("#page-label"),
  previous: document.querySelector("#previous-page"),
  next: document.querySelector("#next-page"),
  products: document.querySelector("#product-analytics"),
  topics: document.querySelector("#topic-analytics"),
  productsEmpty: document.querySelector("#products-empty"),
  topicsEmpty: document.querySelector("#topics-empty"),
};
const sidebar = document.querySelector("#sidebar");
const sidebarToggle = document.querySelector("#sidebarToggle");
const navigationLinks = [...document.querySelectorAll(".nav-link")];

let dashboard = { sessions: [] };
let page = 0;

function updateActiveNavigation() {
  const hash = window.location.hash;
  const activeHash = navigationLinks.some((link) => link.hash === hash)
    ? hash
    : "#overview";
  navigationLinks.forEach((link) => {
    const isActive = link.hash === activeHash;
    link.classList.toggle("active", isActive);
    if (isActive) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  });
}

function formatDate(value) {
  if (!value) return "—";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString();
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (character) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  })[character]);
}

function getQueries() {
  return dashboard.sessions
    .flatMap((session) => session.queries.map((query) => ({
      ...query,
      session_id: session.session_id,
    })))
    .sort((left, right) => right.date.localeCompare(left.date));
}

function renderSessionCategories(queries, field, label) {
  const counts = new Map();
  queries.forEach((query) => {
    const category = query[field] || "Other";
    counts.set(category, (counts.get(category) || 0) + 1);
  });
  const categories = [...counts.entries()].sort((left, right) => right[1] - left[1]);
  const matchedCount = categories.filter(([category]) => category !== "Other").length;
  const details = categories
    .map(([category, count]) => `${category} (${count})`)
    .join(", ");

  return `
    <div class="session-summary">
      <strong>${matchedCount} ${label}${matchedCount === 1 ? "" : "s"}</strong>
      <span>${escapeHtml(details || "—")}</span>
    </div>
  `;
}

function renderSessions() {
  const sessions = dashboard.sessions;
  elements.sessionsMetric.textContent = sessions.length.toLocaleString();
  elements.sessionCount.textContent = `${sessions.length.toLocaleString()} total`;
  elements.sessionsEmpty.classList.toggle("hidden", sessions.length > 0);

  elements.sessionsBody.innerHTML = sessions.slice(0, 10).map((session) => `
    <tr>
      <td><button class="session-id" type="button" data-session="${escapeHtml(session.session_id)}">${escapeHtml(session.session_id)}</button></td>
      <td><span class="env-badge ${escapeHtml(session.env)}">${escapeHtml(session.env || "Unknown")}</span></td>
      <td>${session.queries.length.toLocaleString()}</td>
      <td>${renderSessionCategories(session.queries, "product", "product")}</td>
      <td>${renderSessionCategories(session.queries, "topic", "topic")}</td>
      <td>${escapeHtml(formatDate(session.latest_date))}</td>
    </tr>
  `).join("");
}

function renderQuestions() {
  const queries = getQueries();
  const start = page * PAGE_SIZE;
  const shown = queries.slice(start, start + PAGE_SIZE);
  const pages = Math.ceil(queries.length / PAGE_SIZE);

  elements.queriesMetric.textContent = queries.length.toLocaleString();
  elements.queryCount.textContent = `${queries.length.toLocaleString()} total`;
  elements.developmentMetric.textContent = queries
    .filter((query) => query.env === "development").length.toLocaleString();
  elements.productionMetric.textContent = queries
    .filter((query) => query.env === "production").length.toLocaleString();
  elements.questionsEmpty.classList.toggle("hidden", queries.length > 0);
  elements.questionsBody.innerHTML = shown.map((query) => {
    const isFallback = query.key === "INVALID_GENERATIVE_AI_ANSWER";
    return `
      <tr>
        <td>${escapeHtml(query.session_id)}</td>
        <td>${escapeHtml(formatDate(query.date))}</td>
        <td><span class="env-badge ${escapeHtml(query.env)}">${escapeHtml(query.env || "Unknown")}</span></td>
        <td class="question-cell">${escapeHtml(query.question)}</td>
        <td class="answer-cell">${escapeHtml(query.answer)}${isFallback ? '<span class="fallback-badge">Fallback</span>' : ""}</td>
      </tr>
    `;
  }).join("");

  elements.pageLabel.textContent = queries.length
    ? `${(start + 1).toLocaleString()}–${Math.min(start + PAGE_SIZE, queries.length).toLocaleString()} of ${queries.length.toLocaleString()}`
    : "0 questions";
  elements.previous.disabled = page === 0;
  elements.next.disabled = pages === 0 || page >= pages - 1;
}

function renderProductChart(productCounts) {
  const sortedProducts = productCounts
    .map(([product, count]) => [product, Number(count)])
    .filter(([, count]) => Number.isFinite(count) && count > 0);
  const knownProducts = sortedProducts
    .filter(([product]) => product !== "Other")
    .sort((left, right) => right[1] - left[1]);
  const topProducts = knownProducts.slice(0, 5);
  const otherCount = sortedProducts
    .filter(([product]) => product === "Other")
    .reduce((sum, [, count]) => sum + count, 0)
    + knownProducts.slice(5).reduce((sum, [, count]) => sum + count, 0);
  if (otherCount > 0) topProducts.push(["Others", otherCount]);

  const total = topProducts.reduce((sum, [, count]) => sum + count, 0);
  const colors = [
    "var(--primary-500)",
    "var(--secondary-900)",
    "var(--secondary-700)",
    "var(--primary-900)",
    "var(--neutral-500)",
    "var(--neutral-400)",
  ];
  let accumulated = 0;
  const segments = topProducts.map(([product, count], index) => {
    const start = accumulated;
    accumulated += (count / total) * 100;
    return {
      product,
      count,
      color: colors[index % colors.length],
      start,
      end: accumulated,
    };
  });
  const gradient = segments
    .map(({ color, start, end }) => `${color} ${start}% ${end}%`)
    .join(", ");

  elements.products.innerHTML = `
    <div class="product-donut" role="img" aria-label="Top products by queries, ${segments
      .map(({ product, count }) => `${escapeHtml(product)} ${count}`)
      .join(", ")}">
      <div class="product-donut-hole">
        <strong>${total.toLocaleString()}</strong>
        <span>Queries</span>
      </div>
    </div>
    <div class="product-legend">
      ${segments.map(({ product, count, color }) => {
        const percentage = total ? (count / total) * 100 : 0;
        return `
          <div class="product-legend-row">
            <span class="product-legend-dot" style="--segment-color:${color}"></span>
            <span class="product-legend-name">${escapeHtml(product)}</span>
            <strong>${percentage.toFixed(0)}%</strong>
          </div>
        `;
      }).join("")}
    </div>
  `;
  elements.products.querySelector(".product-donut").style.background =
    `conic-gradient(${gradient})`;
  elements.productsEmpty.classList.toggle("hidden", total > 0);
}

function renderAnalytics() {
  const productCounts = Object.entries(dashboard.product_counts || {});
  const topicCounts = Object.entries(dashboard.topic_counts || {});
  const totalQueries = getQueries().length;

  renderProductChart(productCounts);
  elements.topics.innerHTML = topicCounts.map(([topic, count]) => {
    const percentage = totalQueries ? (count / totalQueries) * 100 : 0;
    return `
      <div class="analytics-row">
        <span class="analytics-name">${escapeHtml(topic)}</span>
        <span class="analytics-track"><span class="analytics-bar topic-bar" style="width:${Math.min(100, percentage)}%"></span></span>
        <strong class="analytics-value">${percentage.toFixed(0)}%</strong>
      </div>
    `;
  }).join("");
  elements.topicsEmpty.classList.toggle("hidden", topicCounts.length > 0);
}

function render() {
  renderSessions();
  renderQuestions();
  renderAnalytics();
}

async function loadDashboard() {
  elements.status.classList.remove("error");
  elements.status.classList.add("loading");
  elements.status.textContent = "Loading session data…";
  document.body.classList.add("is-loading");
  document.body.setAttribute("aria-busy", "true");
  elements.pageLoader.hidden = false;
  elements.environment.disabled = true;

  try {
    const environment = elements.environment.value === "all"
      ? "production,development"
      : elements.environment.value;
    const response = await fetch(`/api/dashboard?env=${environment}`);
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || `Request failed (${response.status}).`);
    dashboard = result;
    page = 0;
    render();
    elements.status.textContent = `Showing ${elements.queriesMetric.textContent} GenAI question-and-answer records.`;
  } catch (error) {
    dashboard = { sessions: [], product_counts: {}, topic_counts: {} };
    render();
    elements.status.classList.add("error");
    elements.status.textContent = error.message || "Could not load session data.";
  } finally {
    elements.status.classList.remove("loading");
    document.body.classList.remove("is-loading");
    document.body.setAttribute("aria-busy", "false");
    elements.pageLoader.hidden = true;
    elements.environment.disabled = false;
  }
}

elements.environment.addEventListener("change", loadDashboard);
window.addEventListener("hashchange", updateActiveNavigation);
sidebarToggle.addEventListener("click", () => {
  const isCollapsed = sidebar.classList.toggle("is-collapsed");
  const action = isCollapsed ? "Expand" : "Collapse";
  sidebarToggle.setAttribute("aria-expanded", String(!isCollapsed));
  sidebarToggle.setAttribute("aria-label", `${action} sidebar`);
  sidebarToggle.title = `${action} sidebar`;
});
elements.previous.addEventListener("click", () => {
  if (page > 0) {
    page -= 1;
    renderQuestions();
  }
});
elements.next.addEventListener("click", () => {
  const pages = Math.ceil(getQueries().length / PAGE_SIZE);
  if (page < pages - 1) {
    page += 1;
    renderQuestions();
  }
});
elements.sessionsBody.addEventListener("click", (event) => {
  const button = event.target.closest("[data-session]");
  if (!button) return;
  const sessionId = button.dataset.session;
  const row = [...elements.questionsBody.rows].find((item) => item.cells[0].textContent === sessionId);
  if (row) row.scrollIntoView({ behavior: "smooth", block: "center" });
  else document.querySelector("#questions").scrollIntoView({ behavior: "smooth" });
});

updateActiveNavigation();
loadDashboard();
