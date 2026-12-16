// The only file that talks to the server. Every request goes through request().
const BASE = `${location.protocol}//${location.hostname}:8000/api/v1`;

// Token in sessionStorage: cleared when the tab closes, but readable by any script on this
// page, so the app never injects HTML and ships a strict Content-Security-Policy.
const TOKEN_KEY = "libcheck.token";

export const token = {
  get: () => sessionStorage.getItem(TOKEN_KEY),
  set: (value) => sessionStorage.setItem(TOKEN_KEY, value),
  clear: () => sessionStorage.removeItem(TOKEN_KEY),
};

export class ApiError extends Error {
  constructor(status, code, message, details) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

function describe(error) {
  const problems = Array.isArray(error.details) ? error.details : [];
  const extra = problems
    .map((d) => [d.field ?? d.loc?.join("."), d.message ?? d.msg].filter(Boolean).join(": "))
    .filter(Boolean)
    .join("; ");
  return extra ? `${error.message} (${extra})` : error.message;
}

async function request(method, path, { params, body } = {}) {
  const url = new URL(BASE + path);
  for (const [key, value] of Object.entries(params ?? {})) {
    if (value !== undefined && value !== null && value !== "") url.searchParams.set(key, value);
  }
  const headers = {};
  if (token.get()) headers.Authorization = `Bearer ${token.get()}`;
  if (body !== undefined) headers["Content-Type"] = "application/json";

  let response;
  try {
    response = await fetch(url, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "network", "Cannot reach the server. Is the API running?");
  }
  if (response.status === 204) return null;
  const data = await response.json().catch(() => null);
  if (response.ok) return data;

  const error = data?.error ?? { code: "error", message: `Request failed (${response.status})` };
  if (response.status === 401 && path !== "/auth/login" && token.get()) {
    token.clear();
    window.dispatchEvent(new Event("libcheck:signed-out"));
  }
  throw new ApiError(response.status, error.code, describe(error), error.details);
}

export const api = {
  get: (path, params) => request("GET", path, { params }),
  post: (path, body) => request("POST", path, { body }),
  patch: (path, body) => request("PATCH", path, { body }),
  delete: (path) => request("DELETE", path),
};
