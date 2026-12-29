import { NextRequest, NextResponse } from "next/server";
import { readBoundedText, rejectCrossOriginMutation } from "@/lib/csrf";

function apiBaseUrl(): string {
  return process.env.INVOICEMIND_API_BASE_URL || "http://localhost:8000";
}

export async function POST(request: NextRequest) {
  const csrf = rejectCrossOriginMutation(request);
  if (csrf) return csrf;
  const raw = await readBoundedText(request, 2048);
  if (raw === null) return NextResponse.json({ error: "Request body is too large." }, { status: 413 });
  let body: { username?: unknown; password?: unknown } | null = null;
  try { body = JSON.parse(raw) as { username?: unknown; password?: unknown }; } catch { return NextResponse.json({ error: "Invalid JSON body." }, { status: 400 }); }
  if (!body || typeof body.username !== "string" || typeof body.password !== "string" ||
      body.username.length < 1 || body.username.length > 128 || body.password.length < 1 || body.password.length > 256) {
    return NextResponse.json({ error: "Enter a valid username and password." }, { status: 400 });
  }
  try {
    const backend = await fetch(`${apiBaseUrl()}/v1/auth/token`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "Accept-Language": "en-US" },
      body: JSON.stringify(body),
      cache: "no-store"
    });
    if (!backend.ok) return NextResponse.json({ error: backend.status === 401 ? "Invalid username or password." : "Sign in failed." }, { status: backend.status });
    const payload = await backend.json() as { access_token?: string };
    if (!payload.access_token) return NextResponse.json({ error: "The API returned no session." }, { status: 502 });
    const response = NextResponse.json({ ok: true });
    response.cookies.set("invoicemind_session", payload.access_token, {
      httpOnly: true, sameSite: "lax", secure: process.env.NODE_ENV === "production",
      path: "/", maxAge: 2 * 60 * 60
    });
    return response;
  } catch {
    return NextResponse.json({ error: "Dibiran service is unavailable." }, { status: 503 });
  }
}
