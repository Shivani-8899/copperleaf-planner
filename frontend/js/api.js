// Thin wrapper around fetch.
// - adds the bearer token and parses JSON
// - turns every failure into an ApiError with a message a person can act on (plus the server's request id)
// - times out slow requests, retries once on network errors and on 502/503 for GET requests
//   (a backend instance may be restarting behind the load balancer, or the database failing over)
const BASE = (window.COPPERLEAF_CONFIG && window.COPPERLEAF_CONFIG.apiBase) || "";
const TOKEN_KEY = "copperleaf_token";
const USER_KEY = "copperleaf_user";
const DEFAULT_TIMEOUT_MS = 30000;

export const session = {
  get token() { return sessionStorage.getItem(TOKEN_KEY); },
  get user() { try { return JSON.parse(sessionStorage.getItem(USER_KEY)); } catch { return null; } },
  save(token, user) { sessionStorage.setItem(TOKEN_KEY, token); sessionStorage.setItem(USER_KEY, JSON.stringify(user)); },
  clear() { sessionStorage.removeItem(TOKEN_KEY); sessionStorage.removeItem(USER_KEY); },
  get isAdmin() { return !!(this.user && this.user.role === "admin"); },
};

export class ApiError extends Error {
  constructor(status, message, { code = "", requestId = "", details = [] } = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status; this.code = code; this.requestId = requestId; this.details = details;
  }
}

const FALLBACK = {
  0: "Cannot reach the server. Check that the app is running (docker compose ps) and your connection.",
  408: "The server took too long to answer. Try again.",
  413: "That request is too large.",
  429: "Too many requests. Wait a moment and try again.",
  500: "Something went wrong on the server. Try again.",
  502: "The server is starting up or restarting. Try again in a few seconds.",
  503: "The service is temporarily unavailable. Try again in a minute.",
  504: "The server took too long to answer. Try again.",
};

const sleep = ms => new Promise(r => setTimeout(r, ms));

async function parseError(res) {
  let data = null;
  try { data = await res.json(); } catch { /* not JSON (e.g. an HTML error page from a proxy) */ }
  const e = data && data.error;
  if (e) return new ApiError(res.status, e.message, { code: e.code, requestId: e.request_id, details: e.details || [] });
  if (data && data.detail) {   // FastAPI default shape, in case a route bypasses the handlers
    const msg = Array.isArray(data.detail) ? data.detail.map(d => d.msg).join("; ") : String(data.detail);
    return new ApiError(res.status, msg);
  }
  return new ApiError(res.status, FALLBACK[res.status] || `Request failed (HTTP ${res.status}).`,
    { requestId: res.headers.get("X-Request-ID") || "" });
}

export async function api(path, { method = "GET", body, timeoutMs = DEFAULT_TIMEOUT_MS, retries } = {}) {
  const canRetry = retries ?? (method === "GET" ? 1 : 0);
  const headers = { "Content-Type": "application/json" };
  if (session.token) headers.Authorization = `Bearer ${session.token}`;

  for (let attempt = 0; ; attempt++) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    let res;
    try {
      res = await fetch(BASE + path, { method, headers, signal: controller.signal,
        body: body === undefined ? undefined : JSON.stringify(body) });
    } catch (err) {
      clearTimeout(timer);
      const timedOut = err.name === "AbortError";
      if (attempt < Math.max(canRetry, 1) && !timedOut) { await sleep(800); continue; }   // network blip: one retry
      if (!navigator.onLine) throw new ApiError(0, "You appear to be offline. Reconnect and try again.");
      throw new ApiError(timedOut ? 408 : 0, timedOut ? FALLBACK[408] : FALLBACK[0]);
    }
    clearTimeout(timer);

    if (res.ok) {
      if (res.status === 204) return null;
      try { return await res.json(); }
      catch { throw new ApiError(res.status, "The server sent a response the app could not read. Try again."); }
    }
    if ((res.status === 502 || res.status === 503) && attempt < canRetry) { await sleep(1500); continue; }

    const error = await parseError(res);
    if (res.status === 401 && !path.startsWith("/api/auth/login")) {
      session.clear();
      if (location.hash !== "#/login") location.hash = "#/login";
      error.message = "Your session has ended. Please sign in again.";
    }
    throw error;
  }
}
