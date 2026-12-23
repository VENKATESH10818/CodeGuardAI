const API_BASE = import.meta.env.VITE_API_URL || "http://127.0.0.1:8000";

async function readResponse(response) {
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.detail || `Request failed (${response.status})`);
  }
  return response.json();
}

function authHeaders() {
  const token = localStorage.getItem("codeguard_access_token");
  return token ? { Authorization: `Bearer ${token}` } : {};
}

async function authenticatedResponse(response) {
  return readResponse(response);
}

async function authenticatedFetch(url, options = {}) {
  const response = await fetch(url, {
    ...options,
    headers: { ...options.headers, ...authHeaders() },
  });
  if (response.status !== 401) return response;
  try {
    await refreshSession();
  } catch {
    throw new Error("Your session has expired. Please sign in again.");
  }
  return fetch(url, {
    ...options,
    headers: { ...options.headers, ...authHeaders() },
  });
}

export async function register(username, password) {
  const response = await fetch(`${API_BASE}/api/auth/register`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
  return readResponse(response);
}

export async function login(username, password) {
  const response = await fetch(`${API_BASE}/api/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
  return readResponse(response);
}

export async function getCurrentUser() {
  const response = await fetch(`${API_BASE}/api/auth/me`, { headers: authHeaders() });
  return readResponse(response);
}

export async function refreshSession() {
  const refreshToken = localStorage.getItem("codeguard_refresh_token");
  if (!refreshToken) throw new Error("Refresh session unavailable.");
  const response = await fetch(`${API_BASE}/api/auth/refresh`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ refresh_token: refreshToken }),
  });
  const result = await readResponse(response);
  localStorage.setItem("codeguard_access_token", result.access_token);
  localStorage.setItem("codeguard_refresh_token", result.refresh_token);
  return result.user;
}

export async function logoutSession() {
  const refreshToken = localStorage.getItem("codeguard_refresh_token");
  await fetch(`${API_BASE}/api/auth/logout`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders() },
    body: JSON.stringify({ refresh_token: refreshToken }),
  }).catch(() => {});
  localStorage.removeItem("codeguard_access_token");
  localStorage.removeItem("codeguard_refresh_token");
}

export async function analyzeZip(file) {
  const form = new FormData();
  form.append("file", file);
  return authenticatedResponse(await authenticatedFetch(`${API_BASE}/api/analyze/upload`, {
    method: "POST",
    headers: authHeaders(),
    body: form,
  }));
}

export async function analyzeGithub(url) {
  return authenticatedResponse(await authenticatedFetch(`${API_BASE}/api/analyze/github`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders() },
    body: JSON.stringify({ url }),
  }));
}

export async function getGithubRepositoryMetadata(url, signal) {
  const params = new URLSearchParams({ url });
  return authenticatedResponse(await authenticatedFetch(`${API_BASE}/api/github/metadata?${params}`, {
    signal,
    headers: authHeaders(),
  }));
}

export async function listAnalyses() {
  return authenticatedResponse(await authenticatedFetch(`${API_BASE}/api/analyses/history`));
}

export async function getAnalysis(id) {
  return authenticatedResponse(await authenticatedFetch(`${API_BASE}/api/analyses/${encodeURIComponent(id)}`));
}

export async function getAppConfig() {
  return readResponse(await fetch(`${API_BASE}/api/config`));
}

export function reportUrl(id, format) {
  return `${API_BASE}/api/analyses/${encodeURIComponent(id)}/report/${format}`;
}

export function generatedTestsUrl(id) {
  return `${API_BASE}/api/analyses/${encodeURIComponent(id)}/generated-tests`;
}

async function downloadAuthenticated(path, filename) {
  const response = await authenticatedFetch(`${API_BASE}${path}`);
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.detail || "Download failed.");
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}

export function downloadReport(id, format) {
  return downloadAuthenticated(
    `/api/analyses/${encodeURIComponent(id)}/report/${format}`,
    `codeguard-report.${format}`,
  );
}

export function downloadGeneratedTests(id) {
  return downloadAuthenticated(
    `/api/analyses/${encodeURIComponent(id)}/generated-tests`,
    "test_codeguard_generated.py",
  );
}

export function downloadProposedPatches(id) {
  return downloadAuthenticated(
    `/api/analyses/${encodeURIComponent(id)}/patches`,
    "proposed-patches.json",
  );
}
