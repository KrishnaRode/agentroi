import { appConfig } from "@/app.config";

export class ApiError extends Error {
  constructor(
    public code: string,
    message: string,
  ) {
    super(message);
  }
}

const base = `${appConfig.apiUrl}/api`;

export async function api<T>(path: string, body?: unknown): Promise<T> {
  let res: Response;
  try {
    res = await fetch(base + path, {
      method: body === undefined ? "GET" : "POST",
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
      cache: "no-store",
    });
  } catch {
    throw new ApiError("offline", "The AgentROI backend is not running. Start everything with ./run.sh");
  }
  const data = await res.json().catch(() => null);
  if (!res.ok) throw new ApiError(data?.error?.code ?? "error", data?.error?.message ?? `HTTP ${res.status}`);
  return data as T;
}

export const apiUrl = (path: string) => base + path;
