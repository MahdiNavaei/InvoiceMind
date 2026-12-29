"use client";

import { useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { Lang } from "@/lib/i18n";

type Page = { page: number; text: string };
type Evidence = { page?: number; snippet?: string; quote?: string; region?: { start?: number; end?: number } };
type Revision = { revision: number; action: string; actor: string; reason: string; created_at: string };

export function RunReviewPanel({ lang, runId, result, pages, history, roles }: {
  lang: Lang; runId: string; result: Record<string, unknown>; pages: Page[] | null; history: Revision[] | null; roles: string[];
}) {
  const fa = lang === "fa";
  const router = useRouter();
  const [field, setField] = useState("total");
  const [value, setValue] = useState(String(result.total ?? ""));
  const [pageNumber, setPageNumber] = useState(pages?.[0]?.page ?? 1);
  const [quote, setQuote] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState("");
  const [tone, setTone] = useState<"error" | "success">("error");
  const evidence = (result.field_evidence || {}) as Record<string, Evidence[]>;
  const fields = ["vendor_name", "buyer_name", "invoice_no", "invoice_date", "subtotal", "tax", "discount", "total", "currency", "currency_unit"];
  const currentPage = useMemo(() => pages?.find((item) => item.page === pageNumber), [pages, pageNumber]);
  const currentRevision = history?.length ? history[history.length - 1].revision : 0;
  const rolesSet = new Set(roles);
  const canCorrect = rolesSet.has("Admin") || rolesSet.has("Reviewer");
  const canApprove = rolesSet.has("Admin") || rolesSet.has("Approver");
  const last = history?.[history.length - 1];
  const setFieldFromEvidence = (next: string) => {
    setField(next);
    setValue(String(result[next] ?? ""));
    const item = evidence[next]?.[0];
    if (item) { setPageNumber(item.page || 1); setQuote(item.snippet || item.quote || ""); }
    else setQuote("");
  };
  async function send(action: "CORRECT" | "APPROVE" | "REJECT") {
    setBusy(true); setFeedback("");
    try {
      const corrections: Record<string, unknown> = {};
      if (action === "CORRECT") {
        const start = currentPage?.text.indexOf(quote) ?? -1;
        if (!currentPage || !quote || start < 0 || currentPage.text.indexOf(quote, start + 1) >= 0) {
          setFeedback(fa ? "نقل‌قول باید دقیق و یکتا در متن صفحه باشد." : "Quote must be exact and unique on the selected source page.");
          setTone("error"); return;
        }
        corrections[field] = { value, page: pageNumber, quote, start, end: start + quote.length };
      }
      if (reason.trim().length < 3) {
        setFeedback(fa ? "دلیل بازبینی را وارد کنید." : "Enter a review reason.");
        setTone("error"); return;
      }
      const response = await fetch(`/api/invoicemind/runs/${encodeURIComponent(runId)}/review`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action, reason, expected_revision: currentRevision, corrections })
      });
      const payload = await response.json() as { detail?: unknown; error?: string; revision?: number };
      if (!response.ok) {
        const detail = typeof payload.detail === "string" ? payload.detail : JSON.stringify(payload.detail || payload.error || "Request failed.");
        setFeedback(detail); setTone("error"); return;
      }
      setFeedback(fa ? `نسخه ${payload.revision} ثبت شد.` : `Revision ${payload.revision} saved.`);
      setTone("success"); setReason("");
      router.refresh();
    } catch {
      setFeedback(fa ? "ارتباط با سرویس بازبینی برقرار نشد." : "Review service is unavailable.");
      setTone("error");
    } finally { setBusy(false); }
  }
  return (
    <section className="card review-workbench">
      <div className="review-head">
        <div><p className="eyebrow">{fa ? "میز بازبینی" : "REVIEW WORKBENCH"}</p><h3>{fa ? "اصلاح، تأیید و رد با شواهد" : "Correct, approve, or reject with evidence"}</h3></div>
        <span className="badge">{fa ? "نسخه" : "Revision"} {currentRevision}</span>
      </div>
      {!pages ? <p className="form-error" role="status">{fa ? "متن منبع برای این اجرا موجود نیست؛ اصلاح و تأیید غیرفعال است." : "Source text is unavailable. Corrections and approval are disabled."}</p> : null}
      {last ? <p className="muted">{fa ? "آخرین اقدام" : "Latest action"}: <strong>{last.action}</strong> · {last.actor} · {last.reason}</p> : <p className="muted">{fa ? "هنوز نسخه بازبینی ثبت نشده است." : "No review revision has been recorded yet."}</p>}
      {canCorrect || canApprove ? (
        <>
          <div className="grid-2">
            <div className="review-source">
              <div className="field">
                <label htmlFor="review-page">{fa ? "صفحه منبع" : "Source page"}</label>
                <select id="review-page" value={pageNumber} onChange={(event) => setPageNumber(Number(event.target.value))} disabled={!pages?.length}>
                  {(pages || []).map((item) => <option key={item.page} value={item.page}>{fa ? "صفحه" : "Page"} {item.page}</option>)}
                </select>
              </div>
              <pre className="source-text" aria-label={fa ? "متن OCR منبع" : "OCR source text"}>{currentPage?.text || (fa ? "متن منبع در دسترس نیست." : "No source text available.")}</pre>
            </div>
            <div>
              {canCorrect ? <>
                <div className="field"><label htmlFor="review-field">{fa ? "فیلد" : "Field"}</label><select id="review-field" value={field} onChange={(event) => setFieldFromEvidence(event.target.value)}>{fields.map((key) => <option key={key} value={key}>{key}</option>)}</select></div>
                <div className="field"><label htmlFor="review-value">{fa ? "مقدار اصلاح‌شده" : "Corrected value"}</label><input id="review-value" value={value} onChange={(event) => setValue(event.target.value)} /></div>
                <div className="field"><label htmlFor="review-quote">{fa ? "نقل‌قول دقیق دارای برچسب فیلد" : "Exact source quote with its field label"}</label><textarea id="review-quote" rows={3} value={quote} onChange={(event) => setQuote(event.target.value)} placeholder={fa ? "مثال: مبلغ کل: ۱۲۵ تومان" : "Example: Total: 125.00 USD"} /></div>
              </> : null}
              <div className="field"><label htmlFor="review-reason">{fa ? "دلیل اقدام" : "Reason for action"}</label><textarea id="review-reason" rows={2} value={reason} onChange={(event) => setReason(event.target.value)} minLength={3} /></div>
              <div className="inline-actions">
                {canCorrect ? <button className="btn secondary" disabled={busy || !pages?.length} onClick={() => send("CORRECT")}>{fa ? "ثبت اصلاح" : "Save correction"}</button> : null}
                {canApprove ? <button className="btn" disabled={busy || !pages?.length} onClick={() => send("APPROVE")}>{fa ? "تأیید نهایی" : "Approve invoice"}</button> : null}
                {canCorrect || canApprove ? <button className="btn ghost" disabled={busy || !pages?.length} onClick={() => send("REJECT")}>{fa ? "رد سند" : "Reject invoice"}</button> : null}
              </div>
            </div>
          </div>
          {feedback ? <p className={tone === "error" ? "form-error" : "review-success"} role="status">{feedback}</p> : null}
        </>
      ) : <p className="muted">{fa ? "نقش حساب شما فقط امکان مشاهده این روند را دارد." : "Your account role is read-only for this workflow."}</p>}
      <h4>{fa ? "تاریخچه نسخه‌ها" : "Revision history"}</h4>
      {!history?.length ? <p className="muted">{fa ? "تاریخچه خالی است." : "History is empty."}</p> : <ol className="revision-list">{history.map((item) => <li key={item.revision}><strong>#{item.revision} · {item.action}</strong><span>{item.actor} · {item.reason}</span></li>)}</ol>}
    </section>
  );
}
