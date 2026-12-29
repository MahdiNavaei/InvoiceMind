import { NextRequest, NextResponse } from "next/server";
import { sessionTokenFromRequest } from "@/lib/session-token";

function apiBaseUrl(): string {
  return process.env.INVOICEMIND_API_BASE_URL || "http://localhost:8000";
}
async function proxy(request: NextRequest, runId: string, method: "GET" | "POST") {
  const token = sessionTokenFromRequest(request);
  if (!token) return NextResponse.json({ error: "Sign in required." }, { status: 401 });
  const body = method === "POST" ? await request.text() : undefined;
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
