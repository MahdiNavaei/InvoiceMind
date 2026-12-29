import { NextRequest, NextResponse } from "next/server";
import { sessionTokenFromRequest } from "@/lib/session-token";
import { readBoundedText, rejectCrossOriginMutation } from "@/lib/csrf";

function apiBaseUrl(): string {
  return process.env.INVOICEMIND_API_BASE_URL || "http://localhost:8000";
}
async function proxy(request: NextRequest, runId: string, method: "GET" | "POST") {
  const token = sessionTokenFromRequest(request);
  if (!token) return NextResponse.json({ error: "Sign in required." }, { status: 401 });
  const csrf = method === "POST" ? rejectCrossOriginMutation(request) : null;
  if (csrf) return csrf;
  const body = method === "POST" ? await readBoundedText(request, 64 * 1024) : undefined;
  if (body === null) return NextResponse.json({ error: "Review request is too large." }, { status: 413 });
  if (method === "POST") {
    try { JSON.parse(body || ""); } catch { return NextResponse.json({ error: "Invalid JSON body." }, { status: 400 }); }
  }
  const backend = await fetch(`${apiBaseUrl()}/v1/runs/${encodeURIComponent(runId)}/review`, {
    method,
    headers: { Authorization: `Bearer ${token}`, "Accept-Language": request.headers.get("accept-language") || "en-US", ...(body ? { "Content-Type": "application/json" } : {}) },
    body,
    cache: "no-store"
  });
  const payload = await backend.json().catch(() => ({ error: "Invalid backend response." }));
  return NextResponse.json(payload, { status: backend.status });
}
export async function GET(request: NextRequest, { params }: { params: Promise<{ runId: string }> }) {
  return proxy(request, (await params).runId, "GET");
}
export async function POST(request: NextRequest, { params }: { params: Promise<{ runId: string }> }) {
  return proxy(request, (await params).runId, "POST");
}
