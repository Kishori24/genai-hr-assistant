// Same-origin deployments may proxy /api. Never send production credentials to localhost.
const configured = (import.meta.env.VITE_API_URL || "").trim().replace(/\/+$/, "");
export const API_ORIGIN = configured || (import.meta.env.DEV ? "http://localhost:8000" : "");
if (import.meta.env.PROD && configured) {
  const endpoint = new URL(configured);
  if (endpoint.protocol !== "https:" || endpoint.origin !== configured ||
      /^(localhost|127\..*|\[::1\])$/i.test(endpoint.hostname)) {
    throw new Error("VITE_API_URL must be a public HTTPS origin.");
  }
}
