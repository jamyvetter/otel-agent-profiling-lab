// Frontend polling client for cluster telemetry
const API_BASE = "/api/v1";

async function fetchClusterStatus() {
  const res = await fetch(`${API_BASE}/status`);
  return res.json();
}

async function checkNodeHealth() {
  const res = await fetch(`${API_BASE}/health`);
  return res.ok;
}

window.addEventListener("DOMContentLoaded", () => {
  console.log("Portal initialized:", API_BASE);
  checkNodeHealth();
});
