/** REST API client for Marico AI General Trade Telecalling FastAPI backend. */

export const API_BASE = "/api";

async function request(path, options = {}) {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  if (!res.ok) {
    const detail = await res.text();
    throw new Error(`API ${res.status}: ${detail}`);
  }
  return res.json();
}

export const api = {
  getHealth: () => request("/health"),
  listRetailers: (params = {}) => {
    const qs = new URLSearchParams(
      Object.entries(params).filter(([, v]) => v !== undefined && v !== "" && v !== false)
    ).toString();
    return request(`/retailers${qs ? `?${qs}` : ""}`);
  },
  getPriorityQueue: (params = {}) => {
    const qs = new URLSearchParams(
      Object.entries(params).filter(([, v]) => v !== undefined && v !== "")
    ).toString();
    return request(`/retailers/queue${qs ? `?${qs}` : ""}`);
  },
  getRetailerBrief: (retailerId) => request(`/retailers/${retailerId}/brief`),
  listProducts: () => request("/catalog/products"),
  getDistributorInventory: (distributorId) => request(`/catalog/inventory/${distributorId}`),
  listScenarios: () => request("/scenarios"),
  getOmsSummary: () => request("/oms/summary"),
  listOrders: () => request("/oms/orders"),
  listCallbacks: () => request("/oms/callbacks"),
  listEscalations: () => request("/oms/escalations"),
  listInsights: () => request("/oms/insights"),
  listSessions: () => request("/oms/sessions"),
  resetDemoDb: () => request("/oms/reset", { method: "POST" }),
};
