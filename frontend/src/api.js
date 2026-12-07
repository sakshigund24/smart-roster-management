const BASE = import.meta.env.VITE_API_URL || "";

export const getActor = () => {
  try { return localStorage.getItem("roster_actor") || "Operations Manager"; } catch { return "Operations Manager"; }
};
export const setActor = (v) => { try { localStorage.setItem("roster_actor", v); } catch { /* ignore */ } };

async function req(method, path, body) {
  const headers = { "X-Actor": encodeURIComponent(getActor()) };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  let res;
  try {
    res = await fetch(BASE + path, { method, headers, body: body !== undefined ? JSON.stringify(body) : undefined });
  } catch {
    const err = new Error("Cannot reach the server. Is the backend running?");
    err.status = 0;
    throw err;
  }
  if (res.status === 204) return null;
  let data = null;
  try { data = await res.json(); } catch { /* empty body */ }
  if (!res.ok) {
    const d = data?.detail;
    const msg = typeof d === "string" ? d : d?.message || (Array.isArray(d) ? d.map((x) => x.msg).join("; ") : `Request failed (${res.status})`);
    const err = new Error(msg);
    err.status = res.status;
    err.detail = d;
    throw err;
  }
  return data;
}

export const api = {
  get: (p) => req("GET", p),
  post: (p, b = {}) => req("POST", p, b),
  patch: (p, b) => req("PATCH", p, b),
  del: (p) => req("DELETE", p),
  base: BASE,
};