import { formatTimestamp, reportSourceLabel, verificationLabel } from "../services/reportUtils.js";

export default function AnalysisHistoryPage({ reports, loading, error, openError, openingId, onOpenReport }) {
  return <>
    <section className="page-intro">
      <div className="eyebrow">LOCAL HISTORY</div>
      <h1>Analysis history</h1>
      <p>Saved reports from this CodeGuard AI backend. History persists in the local SQLite database.</p>
    </section>
    <section className="section">
      <div className="section-heading"><div><span className="step-number">SAVED</span><h2>Recent analyses</h2></div><span className="section-note">Latest {reports.length} reports · maximum 30</span></div>
      {error && <div className="message-banner error" role="alert"><strong>History could not be loaded</strong><p>{error}</p></div>}
      {openError && <div className="message-banner error" role="alert"><strong>Saved report could not be opened</strong><p>{openError}</p></div>}
      {loading && <div className="progress-card" role="status"><div className="progress-line"><span /></div><p>Loading saved analyses…</p></div>}
      {!loading && !error && reports.length === 0 && <div className="history-empty result-panel">
        <div className="empty-state-mark" aria-hidden="true">⌕</div>
        <h2>No saved analyses yet</h2>
        <p>Upload a ZIP archive or connect a public GitHub repository. Completed reports will appear here.</p>
        <div className="empty-state-actions"><a className="primary-button" href="#upload">Upload repository →</a><a className="secondary-button" href="#github">Connect GitHub →</a></div>
      </div>}
      <div className="history-list">
        {reports.map((report) => <article className="history-row" key={report.id}>
          <div className="history-repo">
            <strong>{report.repository.name}</strong>
            <span>{reportSourceLabel(report.source)} · {formatTimestamp(report.created_at)}</span>
          </div>
          <div className="history-stat"><span>Issues</span><strong>{Number.isInteger(report.findings_count) ? report.findings_count : "—"}</strong></div>
          <div className="history-stat"><span>Analysis</span><strong>{report.status || "Not reported"}</strong></div>
          <div className="history-stat"><span>Verification</span><strong className={`verification-text ${report.verification?.status || "unknown"}`}>{verificationLabel(report.verification?.status)}</strong></div>
          <button type="button" className="secondary-button history-open" disabled={Boolean(openingId)} onClick={() => onOpenReport(report)}>{openingId === report.id ? "Opening…" : "Open results →"}</button>
        </article>)}
      </div>
    </section>
  </>;
}
