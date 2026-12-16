import axios from "axios";

declare global {
  interface Window {
    __VIBETRACE_API_TOKEN__?: string;
  }
}

let interceptorRegistered = false;

/**
 * Read the per-session VibeTrace API token from server-injected meta tag,
 * window bootstrap global, or Vite dev environment variable.
 */
export function getApiToken(): string {
  if (typeof document !== "undefined") {
    const meta = document.querySelector('meta[name="vibetrace-api-token"]');
    const metaToken = meta?.getAttribute("content")?.trim();
    if (metaToken) {
      return metaToken;
    }
  }
  if (typeof window !== "undefined" && typeof window.__VIBETRACE_API_TOKEN__ === "string") {
    const winToken = window.__VIBETRACE_API_TOKEN__.trim();
    if (winToken) {
      return winToken;
    }
  }
  const envToken = (import.meta.env?.VITE_VIBETRACE_API_TOKEN as string | undefined)?.trim();
  return envToken || "";
}

/**
 * Configure global axios request interceptor to attach Authorization: Bearer <token>
 * to all outgoing VibeTrace API requests.
 */
export function configureApiAuth(): void {
  if (interceptorRegistered) {
    return;
  }
  interceptorRegistered = true;

  axios.interceptors.request.use((config) => {
    const token = getApiToken();
    if (token) {
      config.headers = config.headers ?? {};
      if (!config.headers.Authorization) {
        config.headers.Authorization = `Bearer ${token}`;
      }
    }
    return config;
  });
}

/**
 * Return WebSocket subprotocol entries carrying the session API token in the
 * Sec-WebSocket-Protocol header so raw tokens never appear in URL access logs.
 */
export function getWsAuthProtocols(): string[] | undefined {
  const token = getApiToken();
  if (!token) {
    return undefined;
  }
  return ["vibetrace-auth", token];
}
