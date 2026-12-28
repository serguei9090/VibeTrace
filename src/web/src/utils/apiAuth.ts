import axios from "axios";

declare global {
  interface Window {
    __VIBETRACE_API_TOKEN__?: string;
  }
}

type AuthListener = () => void;

let interceptorRegistered = false;
const authRequiredListeners = new Set<AuthListener>();
const authSuccessListeners = new Set<AuthListener>();

function notifyAuthRequired(): void {
  for (const listener of authRequiredListeners) {
    try {
      listener();
    } catch {
      // Ignore subscriber errors
    }
  }
}

function notifyAuthSuccess(): void {
  for (const listener of authSuccessListeners) {
    try {
      listener();
    } catch {
      // Ignore subscriber errors
    }
  }
}

/**
 * Subscribe to HTTP 401 authentication-required events from /api/* requests.
 */
export function onAuthRequired(listener: AuthListener): () => void {
  authRequiredListeners.add(listener);
  return () => {
    authRequiredListeners.delete(listener);
  };
}

/**
 * Subscribe to successful session authentication events.
 */
export function onAuthSuccess(listener: AuthListener): () => void {
  authSuccessListeners.add(listener);
  return () => {
    authSuccessListeners.delete(listener);
  };
}

/**
 * Return an explicitly configured development/test API token if present.
 * Never reads DOM meta tags or localStorage so secrets are never persisted in client DOM/storage.
 */
export function getApiToken(): string {
  if (typeof window !== "undefined" && typeof window.__VIBETRACE_API_TOKEN__ === "string") {
    const winToken = window.__VIBETRACE_API_TOKEN__.trim();
    if (winToken) {
      return winToken;
    }
  }
  const envToken = (import.meta.env?.VITE_VIBETRACE_API_TOKEN as string | undefined)?.trim();
  return envToken || "";
}

function isSessionExchangeRequest(url: string | undefined, method: string | undefined): boolean {
  if (!url) {
    return false;
  }
  const normalizedMethod = (method || "get").toLowerCase();
  return normalizedMethod === "post" && url.includes("/api/auth/session");
}

/**
 * Configure global axios defaults and interceptors to send same-origin/loopback
 * credentials (HttpOnly session cookies) and prompt for sign-in on HTTP 401.
 */
export function configureApiAuth(): void {
  if (interceptorRegistered) {
    return;
  }
  interceptorRegistered = true;

  axios.defaults.withCredentials = true;

  axios.interceptors.request.use((config) => {
    config.withCredentials = true;
    const token = getApiToken();
    if (token) {
      config.headers = config.headers ?? {};
      if (!config.headers.Authorization) {
        config.headers.Authorization = `Bearer ${token}`;
      }
    }
    return config;
  });

  axios.interceptors.response.use(
    (response) => response,
    (error) => {
      if (
        axios.isAxiosError(error) &&
        error.response?.status === 401 &&
        !isSessionExchangeRequest(error.config?.url, error.config?.method)
      ) {
        notifyAuthRequired();
      }
      return Promise.reject(error);
    }
  );
}

/**
 * Exchange a VibeTrace API token for a signed HttpOnly session cookie via POST /api/auth/session.
 */
export async function exchangeSessionToken(apiUrl: string, token: string): Promise<void> {
  const trimmed = token.trim();
  if (!trimmed) {
    throw new Error("Please enter a valid VibeTrace API token.");
  }
  await axios.post(
    `${apiUrl}/api/auth/session`,
    { token: trimmed },
    {
      withCredentials: true,
      headers: { "Content-Type": "application/json" },
    }
  );
  notifyAuthSuccess();
}

/**
 * Return WebSocket subprotocol entries when an explicit dev token is configured.
 * In browser cookie-auth mode, returns undefined so the browser sends the HttpOnly session cookie.
 */
export function getWsAuthProtocols(): string[] | undefined {
  const token = getApiToken();
  if (!token) {
    return undefined;
  }
  return ["vibetrace-auth", token];
}
