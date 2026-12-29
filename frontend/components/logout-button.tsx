"use client";
import { useState } from "react";
import { useRouter } from "next/navigation";

export function LogoutButton({ label }: { label: string }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  async function logout() {
    setBusy(true);
    await fetch("/api/auth/logout", { method: "POST" }).catch(() => undefined);
    router.replace("/en/login");
    router.refresh();
  }
  return <button type="button" className="btn secondary logout-button" disabled={busy} onClick={logout}>{busy ? "…" : label}</button>;
}
