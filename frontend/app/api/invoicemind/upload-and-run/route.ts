import { NextRequest, NextResponse } from "next/server";
import { sessionTokenFromRequest } from "@/lib/session-token";
import { rejectCrossOriginMutation } from "@/lib/csrf";

function apiBaseUrl(): string {
  return process.env.INVOICEMIND_API_BASE_URL || "http://localhost:8000";
}

export async function POST(req: NextRequest) {
  const csrf = rejectCrossOriginMutation(req);
  if (csrf) return csrf;
  const declaredLength = Number(req.headers.get("content-length"));
  if (!Number.isFinite(declaredLength) || declaredLength > 26 * 1024 * 1024) {
    return NextResponse.json({ error: "Upload body is missing a valid length or exceeds 25 MiB." }, { status: declaredLength > 0 ? 413 : 411 });
  }
  const form = await req.formData();
  const file = form.get("file");
  const autoRun = String(form.get("auto_run") || "true") !== "false";

  if (!(file instanceof File)) {
    return NextResponse.json({ error: "file is required" }, { status: 400 });
  }

  if (file.size > 25 * 1024 * 1024) return NextResponse.json({ error: "File exceeds 25 MiB." }, { status: 413 });

  const token = sessionTokenFromRequest(req);
  if (!token) {
    return NextResponse.json({ error: "cannot acquire backend token" }, { status: 500 });
  }

  const filename = file.name || "upload.bin";
  const contentType = file.type || "application/octet-stream";
  const payload = Buffer.from(await file.arrayBuffer());

  const uploadRes = await fetch(`${apiBaseUrl()}/v1/documents`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
      "X-Filename": filename,
      "X-Content-Type": contentType,
      "Content-Type": "application/octet-stream"
    },
    body: payload,
    cache: "no-store"
  });
  const uploadBody = (await uploadRes.json()) as Record<string, unknown>;

  let runBody: Record<string, unknown> | null = null;
  if (uploadRes.ok && autoRun && uploadBody.ingestion_status === "ACCEPTED" && typeof uploadBody.id === "string") {
    const runRes = await fetch(`${apiBaseUrl()}/v1/documents/${encodeURIComponent(uploadBody.id)}/runs`, {
      method: "POST",
      headers: { Authorization: `Bearer ${token}` },
      cache: "no-store"
    });
    runBody = (await runRes.json()) as Record<string, unknown>;
  }

  return NextResponse.json(
    {
      upload: uploadBody,
      run: runBody
    },
    { status: uploadRes.ok ? 200 : uploadRes.status }
  );
}
