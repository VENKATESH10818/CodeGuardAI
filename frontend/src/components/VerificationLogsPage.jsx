import { testCount, verificationLabel } from "../services/reportUtils.js";

export default function VerificationLogsPage({ report }) {
  if (!report) {
    return <section className="page-intro verification-empty">
      <div className="eyebrow">SANDBOX OUTPUT</div>
      <h1>Verification logs</h1>
      <p>Run an analysis or open a saved report to inspect its test execution status and captured output.</p>
      <div className="empty-state-actions"><a className="primary-button" href="#upload">Upload repository →</a><a className="secondary-button" href="#history">Open analysis history →</a></div>
    </section>;
  }

  const verification = report.verification || {};
  const output = verification.stdout || "";
  const errors = verification.stderr || "";
  const duration = Number.isFinite(verification.duration_seconds)
    ? `${verification.duration_seconds.toFixed(2)} seconds`
    : "Not available";
  const timeout = Number.isFinite(verification.timeout_seconds)
    ? `${verification.timeout_seconds} seconds`
    : "Not available";

  return <>
    <section className="page-intro">
      <div className="eyebrow">RESTRICTED TEST EXECUTION</div>
      <h1>Verification logs</h1>
      <p>{report.repository.name} · Results shown here come directly from the saved analysis report.</p>
    </section>
    <section className="section verification-dashboard">
      <div className="section-heading"><div><span className="step-number">STATUS</span><h2>Sandbox verification</h2></div><span className={`report-status ${verification.status || "unknown"}`}>{verificationLabel(verification.status)}</span></div>
      {verification.status === "unavailable" && <div className="message-banner warning" role="status">
        <strong>Verification unavailable</strong>
        <p>Tests were not executed. This is not a successful test result.</p>
      </div>}
      <div className="verification-facts">
        <LogMetric label="Test framework" value={verification.test_framework || "Not reported"} />
        <LogMetric label="Total tests" value={testCount(verification.tests_total)} />
        <LogMetric label="Passed" value={testCount(verification.tests_passed)} />
        <LogMetric label="Failed" value={testCount(verification.tests_failed)} />
        <LogMetric label="Errors" value={testCount(verification.tests_errors)} />
        <LogMetric label="Skipped" value={testCount(verification.tests_skipped)} />
        <LogMetric label="Expected failures" value={testCount(verification.tests_xfailed)} />
        <LogMetric label="Unexpected passes" value={testCount(verification.tests_xpassed)} />
        <LogMetric label="Deselected" value={testCount(verification.tests_deselected)} />
        <LogMetric label="Exit code" value={verification.exit_code ?? "—"} />
        <LogMetric label="Execution duration" value={duration} />
        <LogMetric label="Timeout limit" value={timeout} />
      </div>
      {(output || errors) ? <div className="terminal-panel">
        <div className="terminal-heading"><span className="terminal-indicator" /><strong>Captured output</strong><span>Docker · network disabled</span></div>
        {output && <details open><summary>Standard output</summary><pre>{output}</pre></details>}
        {errors && <details open><summary>Standard error</summary><pre className="terminal-error">{errors}</pre></details>}
      </div> : <p className="empty-state verification-no-output">No test output was captured.</p>}
      {verification.comparison && <section className="result-panel comparison-panel">
        <div className="panel-header"><h2>Original vs modified run</h2></div>
        <p>Original: {verificationLabel(verification.original?.status)} · Modified: {verificationLabel(verification.modified?.status)}</p>
        <p>Passed delta: {verification.comparison.tests_passed_delta ?? "n/a"} · Failed delta: {verification.comparison.tests_failed_delta ?? "n/a"} · Error delta: {verification.comparison.tests_errors_delta ?? "n/a"}</p>
      </section>}
      <p className="verification-footnote">The runner uses Docker with networking disabled, read-only mounts, a non-root user, and resource limits. Verification may be unavailable when Docker or the configured image is missing.</p>
    </section>
  </>;
}

function LogMetric({ label, value }) {
  return <article className="log-metric"><span>{label}</span><strong>{value}</strong></article>;
}
