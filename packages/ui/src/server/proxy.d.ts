import type { IncomingMessage, ServerResponse } from "node:http";

export interface ProxyHttpOptions {
  targetOrigin: string;
  trustUpstreamProxy: boolean;
  timeoutMs?: number;
}

export function normalizePeerIp(remoteAddress: string | undefined): string;

export function buildForwardedHeaders(
  incomingHeaders: Record<string, string | string[] | undefined>,
  remoteAddress: string | undefined,
  trustUpstreamProxy: boolean
): Record<string, string | string[]>;

export function proxyHttpRequest(
  req: IncomingMessage,
  res: ServerResponse,
  options: ProxyHttpOptions
): Promise<void>;
