"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import type { DuplicateSignal } from "@/lib/api";
import { Lang } from "@/lib/i18n";

type Page = { page: number; text: string };
type Evidence = { page?: number; snippet?: string; quote?: string; region?: { start?: number; end?: number } };
type Revision = { revision: number; action: string; actor: string; reason: string; created_at: string };

export function RunReviewPanel({ lang, runId, result, pages, history, roles, duplicateSignal }: {
  lang: Lang; runId: string; result: Record<string, unknown>; pages: Page[] | null; history: Revision[] | null; roles: string[];
  duplicateSignal: DuplicateSignal | null;
}) {
  const fa = lang === "fa";
  const router = useRouter();
  const [field, setField] = useState("total");
  const [value, setValue] = useState(String(result.total ?? ""));
  const [pageNumber, setPageNumber] = useState(pages?.[0]?.page ?? 1);
  const [quote, setQuote] = useState("");
  const [poReference, setPoReference] = useState(savedPo?.reference || "");
  const [poCurrency, setPoCurrency] = useState(savedPo?.currency || "USD");
  const [poCurrencyUnit, setPoCurrencyUnit] = useState(savedPo?.currency_unit || "USD");
  const [poLines, setPoLines] = useState(savedPo?.lines?.map((x) => ({ line_number: String(x.line_number), description: x.description, quantity: x.quantity, unit_price: x.unit_price, amount: x.amount })) || [{ line_number: "1", description: "", quantity: "", unit_price: "", amount: "" }]);
  const [grReference, setGrReference] = useState(savedGr?.reference || "");
  const [grPoReference, setGrPoReference] = useState(savedGr?.purchase_order_reference || "");
  const [receiptLines, setReceiptLines] = useState(savedGr?.lines?.map((x) => ({ purchase_order_line_number: String(x.purchase_order_line_number), received_quantity: x.received_quantity })) || [{ purchase_order_line_number: "1", received_quantity: "" }]);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState("");
  const [tone, setTone] = useState<"error" | "success">("error");
  const evidence = (result.field_evidence || {}) as Record<string, Evidence[]>;
  const fields = ["vendor_name", "buyer_name", "invoice_no", "invoice_date", "subtotal", "tax", "discount", "total", "currency", "currency_unit"];
  const currentPage = useMemo(() => pages?.find((item) => item.page === pageNumber), [pages, pageNumber]);
  const savedReconciliation = (result._reconciliation || {}) as { records?: { purchase_order?: { reference?: string; currency?: string; currency_unit?: string; lines?: Array<{ line_number: number; description: string; quantity: string; unit_price: string; amount: string }> }; goods_receipt?: { reference?: string; purchase_order_reference?: string; lines?: Array<{ purchase_order_line_number: number; received_quantity: string }> } } };
  const savedPo = savedReconciliation.records?.purchase_order;
  const savedGr = savedReconciliation.records?.goods_receipt;
  const currentRevision = history?.length ? history[history.length - 1].revision : 0;
  const rolesSet = new Set(roles);
  const canCorrect = rolesSet.has("Admin") || rolesSet.has("Reviewer");
  const canApprove = rolesSet.has("Admin") || rolesSet.has("Approver");
  const last = history?.[history.length - 1];
  const needsDuplicateReview = duplicateSignal?.status === "POTENTIAL_MATCH" || duplicateSignal?.status === "COMPARISON_LIMITED";
  const duplicateReview = (result._duplicate_review || null) as { action?: string; analysis_fingerprint?: string } | null;
  const duplicateReviewCurrent = Boolean(duplicateReview?.analysis_fingerprint && duplicateReview.analysis_fingerprint === duplicateSignal?.analysis_fingerprint);
  const setFieldFromEvidence = (next: string) => {
    setField(next);
    setValue(String(result[next] ?? ""));
    const item = evidence[next]?.[0];
    if (item) { setPageNumber(item.page || 1); setQuote(item.snippet || item.quote || ""); }
    else setQuote("");
  };
  async function send(action: "CORRECT" | "APPROVE" | "REJECT" | "DUPLICATE_DISMISS" | "DUPLICATE_CONFIRM" | "RECONCILE") {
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
      let reconciliation: unknown;
      if (action === "RECONCILE") {
        const hasPo = Boolean(poReference.trim() || poLines.some((line) => line.description.trim() || line.quantity.trim() || line.unit_price.trim() || line.amount.trim()));
        const hasReceipt = Boolean(grReference.trim() || grPoReference.trim() || receiptLines.some((line) => line.received_quantity.trim()));
        reconciliation = {
          purchase_order: hasPo ? {
            reference: poReference.trim(), currency: poCurrency.trim().toUpperCase(), currency_unit: poCurrencyUnit.trim(),
            lines: poLines.map((line) => ({ ...line, line_number: Number(line.line_number) }))
          } : null,
          goods_receipt: hasReceipt ? {
            reference: grReference.trim(), purchase_order_reference: grPoReference.trim(),
            lines: receiptLines.map((line) => ({
              purchase_order_line_number: Number(line.purchase_order_line_number),
              received_quantity: line.received_quantity
            }))
          } : null
        };
      }
      const response = await fetch(`/api/invoicemind/runs/${encodeURIComponent(runId)}/review`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action, reason, expected_revision: currentRevision, corrections, ...(action === "RECONCILE" ? { reconciliation } : {}) })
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
      <section className="duplicate-signal" aria-labelledby="duplicate-signal-title">
        <h4 id="duplicate-signal-title">{fa ? "بررسی تکراری احتمالی" : "Potential duplicate check"}</h4>
        <p className="muted">
          {fa
            ? "این بررسی فقط در مستأجر فعلی و با تطبیق هش دقیق فایل یا فروشنده و شماره فاکتور نرمال‌شده انجام می‌شود. این سیگنال به‌تنهایی سند را رد یا پرداختی انجام نمی‌دهد."
            : "This check is tenant-scoped and uses exact file SHA-256 or normalized vendor plus invoice number. A signal never rejects an invoice or initiates payment by itself."}
        </p>
        {!duplicateSignal ? (
          <p role="status" className="form-error">{fa ? "بررسی تکراری در دسترس نیست." : "Duplicate check is unavailable."}</p>
        ) : duplicateSignal.status === "POTENTIAL_MATCH" ? (
          <>
            <p role="status"><span className="badge warn">{fa ? `تطبیق احتمالی: ${duplicateSignal.candidate_count}` : `Potential matches: ${duplicateSignal.candidate_count}`}</span></p>
            <ul>
              {duplicateSignal.candidates.map((candidate) => (
                <li key={candidate.run_id} style={{ marginBlock: 8 }}>
                  <Link href={`/${lang}/runs/${encodeURIComponent(candidate.run_id)}`}>{candidate.run_id}</Link>
                  <span className="muted"> · {candidate.match_types.join(", ")}</span>
                  <ul>
                    {Object.entries(candidate.comparisons).map(([name, value]) => (
                      <li key={name}>{name}: {value.status} ({value.current ?? "-"} / {value.candidate ?? "-"})</li>
                    ))}
                  </ul>
                </li>
              ))}
            </ul>
          </>
        ) : duplicateSignal.status === "COMPARISON_LIMITED" ? (
          <p role="status" className="form-error">{fa ? "مقایسه به ۵۰۰ اجرای اخیر محدود است؛ نبود تطبیق تأیید نشده است." : "Comparison is limited to the latest 500 runs; a clean result is not established."}</p>
        ) : duplicateSignal.status === "INSUFFICIENT_DATA" ? (
          <p role="status" className="muted">{fa ? "فروشنده و شماره فاکتور کامل نیستند و هش فایل در دسترس نیست." : "Vendor and invoice number are incomplete, and no file hash is available."}</p>
        ) : (
          <p role="status" className="muted">{fa ? "در داده‌های مقایسه‌شده تطبیقی پیدا نشد." : "No match was found in the compared tenant records."}</p>
        )}
        {duplicateSignal?.comparison_limited && duplicateSignal.status === "POTENTIAL_MATCH" ? (
          <p role="status" className="form-error">
            {fa
              ? "پوشش هش فایل کامل نیست یا فقط ۵۰۰ اجرای اخیر بررسی شده است؛ تصمیم بازبینی باید این محدودیت را در نظر بگیرد."
              : "Hash coverage is incomplete or only the latest 500 runs were compared; account for this limit in the reviewer disposition."}
          </p>
        ) : null}
        {duplicateReview ? (
          <p className={duplicateReviewCurrent ? "review-success" : "form-error"} role="status">
            {fa ? "وضعیت بازبینی تکراری: " : "Duplicate review disposition: "}{duplicateReview.action || "-"}
            {!duplicateReviewCurrent ? (fa ? " · این بررسی قدیمی است و باید دوباره انجام شود." : " · This review is stale and must be repeated.") : ""}
          </p>
        ) : null}
        {canCorrect && needsDuplicateReview ? (
          <div className="inline-actions">
            <button className="btn secondary" type="button" disabled={busy} onClick={() => send("DUPLICATE_DISMISS")}>
              {fa ? "ثبت به‌عنوان غیرتکراری" : "Mark as not duplicate"}
            </button>
            <button className="btn ghost" type="button" disabled={busy} onClick={() => send("DUPLICATE_CONFIRM")}>
              {fa ? "تأیید تکراری بودن" : "Confirm duplicate"}
            </button>
          </div>
        ) : null}
      </section>
      <section className="duplicate-signal" aria-labelledby="reconciliation-title">
        <h4 id="reconciliation-title">{fa ? "تطبیق سفارش خرید و رسید کالا" : "Purchase order and goods receipt match"}</h4>
        <p className="muted">{fa ? "با ثبت این اقدام، تطبیق برای تأیید لازم می‌شود. داده‌ها را از اسناد ارائه‌شده وارد کنید؛ سامانه رکورد خرید یا رسیدی نمی‌سازد." : "Submitting this action makes matching required for approval. Enter records from the supplied documents; Dibiran does not create PO or receipt records."}</p>
        {canCorrect ? <>
          <p className="muted">{fa ? "منبع سفارش خرید و رسید: رکوردهای ساختاریافته‌ای که بازبین از اسناد وارد می‌کند. ورود به معنی تأیید ERP نیست." : "Source label: structured records entered by a reviewer from supplied documents. Entry does not verify an ERP record."}</p>
          <div className="grid-2">
            <div className="field"><label htmlFor="po-reference">{fa ? "شماره سفارش خرید" : "Purchase order reference"}</label><input id="po-reference" value={poReference} onChange={(event) => setPoReference(event.target.value)} /></div>
            <div className="field"><label htmlFor="po-currency">{fa ? "ارز سفارش" : "Order currency"}</label><input id="po-currency" value={poCurrency} onChange={(event) => setPoCurrency(event.target.value)} /></div>
            <div className="field"><label htmlFor="po-currency-unit">{fa ? "واحد مبلغ" : "Amount unit"}</label><input id="po-currency-unit" value={poCurrencyUnit} onChange={(event) => setPoCurrencyUnit(event.target.value)} /></div>
          </div>
          <h5>{fa ? "ردیف‌های سفارش خرید" : "Purchase order lines"}</h5>
          {poLines.map((line, index) => <div className="grid-2" key={index}>
            {([
              ["line_number", fa ? "شماره ردیف سفارش" : "PO line number"],
              ["description", fa ? "شرح ردیف سفارش" : "PO line description"],
              ["quantity", fa ? "تعداد سفارش" : "Ordered quantity"],
              ["unit_price", fa ? "قیمت واحد سفارش" : "PO unit price"],
              ["amount", fa ? "مبلغ ردیف سفارش" : "PO line amount"],
            ] as const).map(([key, label]) => <div className="field" key={key}>
              <label htmlFor={`po-line-${index}-${key}`}>{label} {index + 1}</label>
              <input id={`po-line-${index}-${key}`} inputMode={key === "description" ? "text" : "decimal"} value={line[key]}
                onChange={(event) => setPoLines((rows) => rows.map((row, rowIndex) => rowIndex === index ? { ...row, [key]: event.target.value } : row))} />
            </div>)}
          </div>)}
          <div className="inline-actions">
            <button className="btn ghost" type="button" disabled={busy || poLines.length >= 100}
              onClick={() => setPoLines((rows) => [...rows, { line_number: String(rows.length + 1), description: "", quantity: "", unit_price: "", amount: "" }])}>
              {fa ? "افزودن ردیف سفارش" : "Add purchase order line"}
            </button>
            {poLines.length > 1 ? <button className="btn ghost" type="button" disabled={busy} onClick={() => setPoLines((rows) => rows.slice(0, -1))}>{fa ? "حذف آخرین ردیف سفارش" : "Remove last PO line"}</button> : null}
          </div>
          <div className="grid-2">
            <div className="field"><label htmlFor="gr-reference">{fa ? "شماره رسید کالا" : "Goods receipt reference"}</label><input id="gr-reference" value={grReference} onChange={(event) => setGrReference(event.target.value)} /></div>
            <div className="field"><label htmlFor="gr-po-reference">{fa ? "شماره سفارش مرتبط" : "Receipt purchase order reference"}</label><input id="gr-po-reference" value={grPoReference} onChange={(event) => setGrPoReference(event.target.value)} /></div>
          </div>
          <h5>{fa ? "ردیف‌های رسید کالا" : "Goods receipt lines"}</h5>
          {receiptLines.map((line, index) => <div className="grid-2" key={index}>
            <div className="field">
              <label htmlFor={`receipt-line-${index}-po`}>{fa ? "شماره ردیف سفارش" : "Receipt PO line number"} {index + 1}</label>
              <input id={`receipt-line-${index}-po`} inputMode="numeric" value={line.purchase_order_line_number}
                onChange={(event) => setReceiptLines((rows) => rows.map((row, rowIndex) => rowIndex === index ? { ...row, purchase_order_line_number: event.target.value } : row))} />
            </div>
            <div className="field">
              <label htmlFor={`receipt-line-${index}-quantity`}>{fa ? "تعداد دریافت‌شده" : "Received quantity"} {index + 1}</label>
              <input id={`receipt-line-${index}-quantity`} inputMode="decimal" value={line.received_quantity}
                onChange={(event) => setReceiptLines((rows) => rows.map((row, rowIndex) => rowIndex === index ? { ...row, received_quantity: event.target.value } : row))} />
            </div>
          </div>)}
          <div className="inline-actions">
            <button className="btn ghost" type="button" disabled={busy || receiptLines.length >= 100}
              onClick={() => setReceiptLines((rows) => [...rows, { purchase_order_line_number: String(rows.length + 1), received_quantity: "" }])}>
              {fa ? "افزودن ردیف رسید" : "Add goods receipt line"}
            </button>
            {receiptLines.length > 1 ? <button className="btn ghost" type="button" disabled={busy} onClick={() => setReceiptLines((rows) => rows.slice(0, -1))}>{fa ? "حذف آخرین ردیف رسید" : "Remove last receipt line"}</button> : null}
          </div>
          <button className="btn secondary" type="button" disabled={busy} onClick={() => send("RECONCILE")}>{fa ? "ثبت و اجرای تطبیق" : "Require and run reconciliation"}</button>
        </> : null}
        {(() => {
          const reconciliation = (result._reconciliation || null) as { status?: string; current?: boolean; issues?: string[]; lines?: Array<{ invoice_line?: number; status?: string; issues?: string[] }> } | null;
          if (!reconciliation) return <p className="muted" role="status">{fa ? "تطبیق سفارش خرید هنوز برای این اجرا لازم نشده است." : "PO and receipt matching has not been required for this run."}</p>;
          return <div role="status" className={reconciliation.status === "FULL_MATCH" && reconciliation.current ? "review-success" : "form-error"}>
            <strong>{fa ? "وضعیت تطبیق: " : "Reconciliation status: "}{reconciliation.status || "INSUFFICIENT_EVIDENCE"}</strong>
            {!reconciliation.current ? <p>{fa ? "این تطبیق پس از تغییر فاکتور قدیمی شده است." : "This reconciliation is stale after an invoice revision."}</p> : null}
            {reconciliation.issues?.length ? <p>{reconciliation.issues.join(", ")}</p> : null}
            {reconciliation.lines?.map((line) => <p key={line.invoice_line}>{fa ? "ردیف فاکتور" : "Invoice line"} {line.invoice_line}: {line.status} {line.issues?.join(", ")}</p>)}
          </div>;
        })()}
      </section>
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
