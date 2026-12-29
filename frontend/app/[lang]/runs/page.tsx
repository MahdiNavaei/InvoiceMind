import Link from "next/link";

import { EmptyBlock } from "@/components/empty-block";
import { RunsBrowser, RunRow } from "@/components/runs-browser";
import { StatusBlock } from "@/components/status-block";
import { fetchRuns } from "@/lib/api";
import { Lang } from "@/lib/i18n";

export default async function RunsPage({ params }: { params: Promise<{ lang: string }> }) {
  const { lang } = await params;
  const safeLang: Lang = lang === "fa" ? "fa" : "en";
  const isFa = safeLang === "fa";
  const inbox = await fetchRuns(300);
  const rows: RunRow[] = (inbox?.items ?? []).map((run) => ({
    runId: run.run_id,
    status: run.status,
    lastEvent: run.status,
    timestamp: run.created_at,
    reviewDecision: run.review_decision ?? null,
    reasonCodes: [],
    errorCode: run.error_code ?? null,
    duplicateStatus: run.duplicate_status ?? "INSUFFICIENT_DATA",
    duplicateCandidateCount: run.duplicate_candidate_count ?? 0
  }));
  const apiConnected = Boolean(inbox);

  const successCount = rows.filter((row) => row.status === "SUCCESS").length;
  const reviewCount = rows.filter((row) => row.status === "NEEDS_REVIEW").length;
  const failedCount = rows.filter((row) => row.status === "FAILED").length;

  return (
    <>
      <section className="hero-block">
        <p className="eyebrow">{isFa ? "مانیتورینگ اجرا" : "Run Monitoring"}</p>
        <h2 className="hero-title">{isFa ? "ردیابی کامل وضعیت هر اجرا و تصمیم‌گیری سریع" : "Track every run status and react fast"}</h2>
        <p className="hero-copy">
          {isFa
            ? "این صفحه از فهرست اجراهای واقعی و محدود به مستأجر استفاده می‌کند و وضعیت و تصمیم بازبینی را قابل جستجو می‌کند."
            : "This inbox reads tenant-scoped run records and lets you search current status and review decision."}
        </p>
        <div className="kpi-grid" style={{ marginTop: 12 }}>
          <article className="kpi-tile">
            <p className="kpi-label">{isFa ? "کل اجراهای شناخته‌شده" : "Known Runs"}</p>
            <div className="kpi-value">{rows.length}</div>
          </article>
          <article className="kpi-tile">
            <p className="kpi-label">SUCCESS</p>
            <div className="kpi-value">{successCount}</div>
          </article>
          <article className="kpi-tile">
            <p className="kpi-label">NEEDS_REVIEW</p>
            <div className="kpi-value">{reviewCount}</div>
          </article>
          <article className="kpi-tile">
            <p className="kpi-label">FAILED</p>
            <div className="kpi-value">{failedCount}</div>
          </article>
        </div>
        {!apiConnected ? (
          <div style={{ marginTop: 12 }}>
            <StatusBlock
              tone="warning"
              title={isFa ? "اتصال audit events برقرار نیست" : "Audit events are unavailable"}
              description={
                isFa
                  ? "فهرست اجراها هنگام قطع اتصال API در دسترس نیست."
                  : "Run records are unavailable while the API is unreachable."
              }
            />
          </div>
        ) : null}
      </section>

      {rows.length === 0 ? (
        <section className="card">
          <EmptyBlock
            title={isFa ? "اجرایی پیدا نشد" : "No run has been found"}
            description={
              isFa
                ? "برای شروع، یک سند در صفحه Upload ارسال کنید تا اولین run ساخته شود."
                : "Start by uploading a document in the Upload page to create your first run."
            }
            actions={
              <>
                <Link href={`/${safeLang}/upload`} className="btn">
                  {isFa ? "شروع Upload" : "Start Upload"}
                </Link>
                <Link href={`/${safeLang}/dashboard`} className="btn secondary">
                  {isFa ? "بازگشت به داشبورد" : "Back to Dashboard"}
                </Link>
              </>
            }
          />
        </section>
      ) : (
        <RunsBrowser lang={safeLang} rows={rows} />
      )}
    </>
  );
}
