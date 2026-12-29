import { NextRequest, NextResponse } from "next/server";\nimport { sessionTokenFromRequest } from "@/lib/session-token";

function apiBaseUrl(): string {
  return process.env.INVOICEMIND_API_BASE_URL || "http://localhost:8000";
}

type ActionRequest = {
  action?: "cancel" | "replay";
};

export async function POST(req: NextRequest, { params }: { params: Promise<{ runId: string }> }) {
  const { runId } = await params;
  const body = (await req.json().catch(() => ({}))) as ActionRequest;
  const action = body.action;
  if (action !== "cancel" && action !== "replay") {
    return NextResponse.json({ error: "action must be cancel or replay" }, { status: 400 });
  }

  const token = sessionTokenFromRequest(req);
  if (!token) {
    return NextResponse.json({ error: "cannot acquire backend token" }, { status: 500 });
  }

  const backendRes = await fetch(`${apiBaseUrl()}/v1/runs/${encodeURIComponent(runId)}/${action}`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
      "Accept-Language": "en-US"
    },
    cache: "no-store"
  });

  const payload = (await backendRes.json().catch(() => ({ error: "invalid backend response" }))) as Record<string, unknown>;
  return NextResponse.json(payload, { status: backendRes.status });
}
