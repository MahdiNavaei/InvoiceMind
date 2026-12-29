"use client";

import { FormEvent, useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { Lang } from "@/lib/i18n";

export function LoginForm({ lang }: { lang: Lang }) {
  const fa = lang === "fa";
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    const data = new FormData(event.currentTarget);
    try {
      const response = await fetch("/api/auth/login", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username: data.get("username"), password: data.get("password") })
      });
      const payload = await response.json() as { error?: string };
      if (!response.ok) { setError(payload.error || (fa ? "ورود انجام نشد." : "Sign in failed.")); return; }
      router.replace("/" + lang + "/dashboard");
      router.refresh();
    } catch {
      setError(fa ? "ارتباط با سرویس برقرار نشد." : "Could not reach the sign-in service.");
    } finally { setBusy(false); }
  }
  return (
    <main className="login-page" dir={fa ? "rtl" : "ltr"}>
      <section className="login-card">
        <p className="eyebrow">Dibiran · {fa ? "پردازش و بازبینی هوشمند فاکتور" : "Intelligent Invoice Processing & Review"}</p>
        <h1>{fa ? "ورود امن" : "Sign in securely"}</h1>
        <p className="muted">{fa ? "با حساب سازمانی خود وارد شوید." : "Use your organization account to continue."}</p>
        <form onSubmit={submit}>
          <div className="field"><label htmlFor="username">{fa ? "نام کاربری" : "Username"}</label><input id="username" name="username" autoComplete="username" required maxLength={128} /></div>
          <div className="field"><label htmlFor="password">{fa ? "گذرواژه" : "Password"}</label><input id="password" name="password" type="password" autoComplete="current-password" required maxLength={256} /></div>
          {error ? <p className="form-error" role="alert">{error}</p> : null}
          <button className="btn login-submit" disabled={busy}>{busy ? (fa ? "در حال ورود…" : "Signing in…") : (fa ? "ورود" : "Sign in")}</button>
        </form>
        <div className="language-switch"><Link href="/en/login" className={lang === "en" ? "lang-chip active" : "lang-chip"}>English</Link><Link href="/fa/login" className={lang === "fa" ? "lang-chip active" : "lang-chip"}>فارسی</Link></div>
      </section>
    </main>
  );
}
