import { fetch } from "@/core/api/fetcher";
import { getBackendBaseURL } from "@/core/config";

import type { MCPConfig, MCPServerConfig } from "./types";

export type MCPScope = "deployment" | "user";
const configPath = (scope: MCPScope) =>
  scope === "user" ? "/api/mcp/personal/config" : "/api/mcp/config";

export class MCPConfigRequestError extends Error {
  readonly status: number;
  constructor(status: number, message: string) {
    super(message);
    this.name = "MCPConfigRequestError";
    this.status = status;
  }
  get isAdminRequired(): boolean {
    return this.status === 403;
  }
}

async function readErrorDetail(
  response: Response,
  fallback: string,
): Promise<string> {
  const error = (await response.json().catch(() => ({}))) as {
    detail?: unknown;
  };
  return typeof error.detail === "string" ? error.detail : fallback;
}

export async function requestMCPLoginUrl(): Promise<string> {
  const response = await fetch(`${getBackendBaseURL()}/api/mcp/login`, {
    method: "POST",
  });
  if (!response.ok) {
    throw new MCPConfigRequestError(
      response.status,
      await readErrorDetail(response, "MCP 平台登录失败，请稍后重试"),
    );
  }

  const result = (await response.json()) as { url?: unknown };
  if (typeof result.url !== "string" || result.url.trim().length === 0) {
    throw new Error("MCP 平台未返回有效跳转地址");
  }

  const url = result.url.trim();
  try {
    const parsedUrl = new URL(url);
    if (parsedUrl.protocol !== "http:" && parsedUrl.protocol !== "https:") {
      throw new Error();
    }
  } catch {
    throw new Error("MCP 平台返回的跳转地址无效");
  }
  return url;
}

export async function loadMCPConfig(scope: MCPScope = "deployment") {
  const response = await fetch(`${getBackendBaseURL()}${configPath(scope)}`);
  if (!response.ok) {
    throw new MCPConfigRequestError(
      response.status,
      await readErrorDetail(response, "Failed to load MCP configuration"),
    );
  }
  return response.json() as Promise<MCPConfig>;
}

export async function updateMCPConfig(config: MCPConfig) {
  const response = await fetch(`${getBackendBaseURL()}/api/mcp/config`, {
    method: "PUT",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify(config),
  });
  if (!response.ok) {
    throw new MCPConfigRequestError(
      response.status,
      await readErrorDetail(response, "Failed to update MCP configuration"),
    );
  }
  return response.json();
}

async function mutateMCPServerConfig(
  path: string,
  method: "POST" | "PUT" | "DELETE",
  body: unknown | undefined,
  fallback: string,
) {
  const request: RequestInit = { method };
  if (body !== undefined) {
    request.headers = {
      "Content-Type": "application/json",
    };
    request.body = JSON.stringify(body);
  }
  const response = await fetch(`${getBackendBaseURL()}${path}`, request);
  if (!response.ok) {
    throw new MCPConfigRequestError(
      response.status,
      await readErrorDetail(response, fallback),
    );
  }
  return response.json() as Promise<MCPConfig>;
}

export function createMCPServers(
  servers: Record<string, MCPServerConfig>,
  scope: MCPScope = "deployment",
) {
  return mutateMCPServerConfig(
    `${configPath(scope)}/servers`,
    "POST",
    { mcp_servers: servers },
    "Failed to add MCP servers",
  );
}

export function updateMCPServer(
  serverName: string,
  server: MCPServerConfig,
  scope: MCPScope = "deployment",
) {
  return mutateMCPServerConfig(
    `${configPath(scope)}/server`,
    "PUT",
    { server_name: serverName, server },
    "Failed to update MCP server",
  );
}

export function deleteMCPServer(
  serverName: string,
  scope: MCPScope = "deployment",
) {
  return mutateMCPServerConfig(
    `${configPath(scope)}/servers/${encodeURIComponent(serverName)}`,
    "DELETE",
    undefined,
    "Failed to delete MCP server",
  );
}

export async function updateMCPServerState(
  serverName: string,
  enabled: boolean,
  scope: MCPScope = "deployment",
) {
  const response = await fetch(`${getBackendBaseURL()}${configPath(scope)}`, {
    method: "PATCH",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      server_name: serverName,
      enabled,
    }),
  });
  if (!response.ok) {
    throw new MCPConfigRequestError(
      response.status,
      await readErrorDetail(response, "Failed to update MCP server"),
    );
  }
  return response.json() as Promise<MCPConfig>;
}
