import { formatTimestamp, reportSourceLabel, verificationLabel } from "../services/reportUtils.js";

export default function OverviewPage({ reports, historyLoading, historyError, openingId, onOpenReport }) {
  const latestReport = reports[0];
  return <>
    <section className="hero overview-hero">
      <div><div className="eyebrow"><span className="sparkle">✳</span> LOCAL-FIRST CODE REVIEW</div>
        <h1>Understand your code.<br /><span>Ship with confidence.</span></h1>
        <p>Analyze a repository, review actionable findings, and inspect test results from the restricted verification runner.</p>
        <div className="hero-actions"><a className="primary-button" href="#upload">Analyze a ZIP →</a><a className="secondary-button" href="#github">Connect GitHub</a></div>
      </div>
      <div className="hero-art" aria-hidden="true"><div className="orbit orbit-one" /><div className="orbit orbit-two" /><div className="shield">✓</div><div className="orbit-dot dot-a" /><div className="orbit-dot dot-b" /></div>
    </section>

    <section className="section overview-stats">
      <div className="overview-stat"><span>Recent reports loaded</span><strong>{historyLoading ? "…" : reports.length}</strong></div>
      <div className="overview-stat"><span>Latest repository</span><strong>{latestReport?.repository?.name || "No analyses yet"}</strong></div>
      <div className="overview-stat"><span>Latest verification</span><strong>{latestReport ? verificationLabel(latestReport.verification?.status) : "Not available"}</strong></div>
    </section>

    <section className="section">
      <div className="section-heading"><div><span className="step-number">RECENT</span><h2>Recent analyses</h2></div><a href="#history" className="text-link">View history →</a></div>
      {historyError && <div className="message-banner error" role="alert"><strong>History could not be loaded</strong><p>{historyError}</p></div>}
      {historyLoading && <div className="progress-card" role="status"><div className="progress-line"><span /></div><p>Loading saved analyses…</p></div>}
      {!historyLoading && !historyError && reports.length === 0 && <div className="overview-empty result-panel">
        <p>No repository analyses have been saved yet.</p>
        <div className="empty-state-actions"><a className="primary-button" href="#upload">Upload repository →</a><a className="secondary-button" href="#github">Connect GitHub →</a></div>
      </div>}
      {reports.length > 0 && <div className="recent-list">
        {reports.slice(0, 5).map((item) => <button className="recent-analysis" key={item.id} type="button" disabled={Boolean(openingId)} onClick={() => onOpenReport(item)}>
          <span className="recent-analysis-name"><strong>{item.repository.name}</strong><small>{reportSourceLabel(item.source)} · {formatTimestamp(item.created_at)}</small></span>
          <span className="recent-analysis-issues">{Number.isInteger(item.findings_count) ? item.findings_count : "—"} issues</span>
          <span className={`verification-text ${item.verification?.status || "unknown"}`}>{verificationLabel(item.verification?.status)}</span>
          <span className="quick-action-arrow" aria-hidden="true">{openingId === item.id ? "…" : "→"}</span>
        </button>)}
      </div>}
    </section>

    <section className="section overview-workflow">
      <div className="section-heading"><div><span className="step-number">FLOW</span><h2>Analyze → detect → verify → report</h2></div></div>
      <div className="overview-pipeline">
        {["Extract repository", "Inspect supported code", "Review findings", "Generate Python tests", "Verify in Docker", "Export report"].map((step, index) =>
          <div className="pipeline-step" key={step}><span>{String(index + 1).padStart(2, "0")}</span><strong>{step}</strong></div>)}
      </div>
    </section>
  </>;
}
