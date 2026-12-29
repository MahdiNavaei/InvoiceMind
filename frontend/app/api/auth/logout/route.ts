import { NextRequest, NextResponse } from "next/server";
import { sessionTokenFromRequest } from "@/lib/session-token";
import { rejectCrossOriginMutation } from "@/lib/csrf";

function apiBaseUrl(): string {
  return process.env.INVOICEMIND_API_BASE_URL || "http://localhost:8000";
}

export async function POST(request: NextRequest) {
  const csrf = rejectCrossOriginMutation(request);
  if (csrf) return csrf;
  const token = sessionTokenFromRequest(request);
  if (token) {
    await fetch(`${apiBaseUrl()}/v1/auth/logout`, {
      method: "POST", headers: { Authorization: `Bearer ${token}` }, cache: "no-store"
    }).catch(() => undefined);
  }
  const response = NextResponse.json({ ok: true });
  response.cookies.set("invoicemind_session", "", { httpOnly: true, sameSite: "lax", secure: process.env.NODE_ENV === "production", path: "/", maxAge: 0 });
  return response;
}
