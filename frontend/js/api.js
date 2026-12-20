/* WarmRelay - API client (frontend) */
// Same-origin by default (Flask locally, CloudFront in production).
// To point the frontend at a separate API host, set window.WARMRELAY_API_BASE
// before this script loads, e.g.
//   window.WARMRELAY_API_BASE = "https://xxxx.execute-api.ap-south-1.amazonaws.com/prod/api";
const API_BASE = (window.WARMRELAY_API_BASE || (window.location.origin + "/api")).replace(/\/+$/, "");

let token = localStorage.getItem("wr_token") || "";

function setToken(t) {
  token = t;
  try {
    if (t) localStorage.setItem("wr_token", t);
    else localStorage.removeItem("wr_token");
  } catch (e) {
    console.warn("localStorage not available", e);
  }
}

async function request(path, opts = {}) {
  const headers = { "Content-Type": "application/json", ...opts.headers };
  if (token) headers.Authorization = "Bearer " + token;
  const res = await fetch(API_BASE + path, {
    ...opts,
    headers,
  });
  let data = null;
  try { data = await res.json(); } catch (e) { data = {}; }
  if (!res.ok) {
    const err = new Error(data.error || "Request failed");
    err.status = res.status;
    err.data = data;
    throw err;
  }
  return data;
}

const api = {
  // Auth
  register: (body) => request("/auth/register", { method: "POST", body: JSON.stringify(body) }),
  confirmSignup: (body) => request("/auth/confirm-signup", { method: "POST", body: JSON.stringify(body) }),
  resendConfirmation: (body) => request("/auth/resend-confirmation", { method: "POST", body: JSON.stringify(body) }),
  forgotPassword: (body) => request("/auth/forgot-password", { method: "POST", body: JSON.stringify(body) }),
  resetPassword: (body) => request("/auth/reset-password", { method: "POST", body: JSON.stringify(body) }),
  login: (body) => request("/auth/login", { method: "POST", body: JSON.stringify(body) }),
  googleAuth: (body) => request("/auth/google", { method: "POST", body: JSON.stringify(body) }),
  authProviders: () => request("/auth/providers"),
  logout: () => request("/auth/logout", { method: "POST" }),
  me: () => request("/auth/me"),
  updateProfile: (body) => request("/auth/profile", { method: "PUT", body: JSON.stringify(body) }),

  // Donations
  listDonations: (params = {}) => {
    const qs = new URLSearchParams(params).toString();
    return request("/donations" + (qs ? "?" + qs : ""));
  },
  createDonation: (body) => request("/donations", { method: "POST", body: JSON.stringify(body) }),
  deleteDonation: (id) => request("/donations/" + id, { method: "DELETE" }),

  // Requests
  listRequests: () => request("/requests"),
  createRequest: (body) => request("/requests", { method: "POST", body: JSON.stringify(body) }),
  deleteRequest: (id) => request("/requests/" + id, { method: "DELETE" }),
  setRequestStatus: (id, status) => request("/requests/" + id, { method: "PATCH", body: JSON.stringify({ status }) }),
  shortage: () => request("/requests/shortage"),

  // Allocations
  recommend: (body) => request("/allocations/recommend", { method: "POST", body: JSON.stringify(body) }),
  createAllocation: (body) => request("/allocations", { method: "POST", body: JSON.stringify(body) }),
  listAllocations: () => request("/allocations"),

  // Deliveries
  listDeliveries: () => request("/deliveries"),
  claimDelivery: (id) => request("/deliveries/" + id + "/claim", { method: "POST" }),
  pickupDelivery: (id) => request("/deliveries/" + id + "/pickup", { method: "POST" }),
  deliverDelivery: (id, code) => request("/deliveries/" + id + "/deliver", { method: "POST", body: JSON.stringify({ delivery_code: code }) }),
  verifyCode: (code) => request("/deliveries/verify/" + encodeURIComponent(code)),
  stats: () => request("/deliveries/stats"),

  health: () => request("/health"),
};