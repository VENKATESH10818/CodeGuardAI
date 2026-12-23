import { useMemo, useState } from "react";
import { downloadGeneratedTests, downloadProposedPatches, downloadReport } from "../services/api.js";
import { formatTimestamp, reportSourceLabel, testCount, verificationLabel } from "../services/reportUtils.js";
import AnalysisWorkflow from "./AnalysisWorkflow.jsx";

const severityOrder = { critical: 0, high: 1, medium: 2, low: 3 };

export default function AnalysisResultsPage({ report, loading = false }) {
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("all");
  const [severity, setSeverity] = useState("all");
  const [sortOrder, setSortOrder] = useState("high-low");
  const fixesByFinding = useMemo(
    () => new Map(report.suggested_fixes.map((fix) => [fix.finding_id, fix])),
    [report.suggested_fixes],
  );
  const categoryOptions = useMemo(
    () => [...new Set(report.findings.map((finding) => finding.category))].sort(),
    [report.findings],
  );
  const normalizedQuery = query.trim().toLowerCase();
  const filteredFindings = report.findings
    .map((finding, index) => ({ finding, index }))
    .filter(({ finding }) => {
      const text = `${finding.title} ${finding.file}`.toLowerCase();
      return (!normalizedQuery || text.includes(normalizedQuery)) &&
        (category === "all" || finding.category === category) &&
        (severity === "all" || finding.severity === severity);
    })
    .sort((a, b) => {
      const difference = (severityOrder[a.finding.severity] ?? 99) - (severityOrder[b.finding.severity] ?? 99);
      return sortOrder === "high-low" ? difference : -difference;
    });
  const activeFilters = normalizedQuery || category !== "all" || severity !== "all";
  const countsBySeverity = Object.keys(severityOrder).reduce((counts, level) => {
    counts[level] = report.findings.filter((finding) => finding.severity === level).length;
    return counts;
  }, {});

  function navigateToFinding(index) {
    setQuery("");
    setCategory("all");
    setSeverity("all");
    window.setTimeout(() => {
      document.getElementById(`finding-${index}`)?.scrollIntoView({ behavior: "smooth", block: "center" });
    }, 0);
  }

  const verification = report.verification;
  const codeFixes = report.code_fixes || { applied: 0, manual: 0 };
  const metrics = [
    ["Files analyzed", report.repository.files_analyzed, "blue"],
    ["Issues detected", report.findings.length, "violet"],
    ["Security findings", report.summary.security, "orange"],
    ["Tests passed", testCount(verification.tests_passed), "green"],
    ["Tests failed", testCount(verification.tests_failed), "red"],
    ["Fixes applied", codeFixes.applied, "green"],
    ["Manual fixes", codeFixes.manual, "orange"],
    ["Verification", verificationLabel(verification.status), verification.status],
  ];
  const recommendations = [...report.suggested_fixes].sort((a, b) =>
    (severityOrder[severityFor(report.findings, a.finding_id)] ?? 99) -
    (severityOrder[severityFor(report.findings, b.finding_id)] ?? 99));

  return <section className="section results-section">
    <div className="page-intro results-intro">
      <div className="eyebrow">ANALYSIS REPORT</div>
      <h1>Project overview</h1>
      <p>Findings are rule-based signals. Review their source context before making changes.</p>
    </div>

    <section className="result-panel project-overview" aria-label="Project overview">
      <div className="project-overview-heading">
        <div className="repo-mark" aria-hidden="true">C</div>
        <div className="repo-name"><strong>{report.repository.name}</strong><span>{reportSourceLabel(report.source)}{report.repository.owner ? ` · ${report.repository.owner}` : ""}</span></div>
        <span className={`report-status ${report.status === "completed" ? "complete" : "warning"}`}>{report.status || "Status not recorded"}</span>
      </div>
      <div className="project-metadata">
        <Metadata label="Languages" value={report.repository.languages.join(", ") || "Not detected"} />
        <Metadata label="Analyzed" value={formatTimestamp(report.created_at)} />
        <Metadata label="Files analyzed" value={report.repository.files_analyzed} />
      </div>
      <div className="report-actions">
        <details className="export-menu">
          <summary className="secondary-button">Export report <span>⌄</span></summary>
          <div className="export-options">
            <button type="button" onClick={() => downloadReport(report.id, "html").catch(() => {})}>Open HTML report</button>
            <button type="button" onClick={() => downloadReport(report.id, "json").catch(() => {})}>Download JSON</button>
            <button type="button" onClick={() => downloadReport(report.id, "md").catch(() => {})}>Download Markdown</button>
          </div>
        </details>
        {report.generated_tests_file && <button type="button" className="text-link" onClick={() => downloadGeneratedTests(report.id).catch(() => {})}>Download generated tests ↓</button>}
        <button type="button" className="text-link" onClick={() => downloadProposedPatches(report.id).catch(() => {})}>Download proposed patches ↓</button>
      </div>
      <p className="export-limitation">PDF export is not supported by the current report API.</p>
    </section>

    <div className="metric-grid results-metric-grid">
      {metrics.map(([label, value, tone]) => <Metric key={label} label={label} value={value} tone={tone} />)}
    </div>

    <section className="result-panel quality-panel">
      <div className="panel-header"><h2>Code quality overview</h2><span className="section-note">Metrics not measured by this analyzer</span></div>
      <div className="quality-metrics">
        <Metric label="Code quality score" value="Not available" tone="muted" />
        <Metric label="Maintainability" value="Not available" tone="muted" />
        <Metric label="Test coverage" value="Not available" tone="muted" />
      </div>
    </section>

    <AnalysisWorkflow report={report} loading={loading} />
    <section className="section findings-section" aria-labelledby="findings-heading">
      <div className="section-heading"><div><span className="step-number">FINDINGS</span><h2 id="findings-heading">Issues explorer</h2></div><span className="section-note">{filteredFindings.length} of {report.findings.length} shown</span></div>
      <div className="severity-counts" aria-label="Issue counts by severity">
        {Object.entries(countsBySeverity).map(([level, count]) => <span className={`severity-count ${level}`} key={level}><strong>{count}</strong> {capitalize(level)}</span>)}
      </div>
      <div className="results-filter-bar">
        <label>Search title or filename<input type="search" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="e.g. SQL injection or src/main.py" /></label>
        <label>Category<select value={category} onChange={(event) => setCategory(event.target.value)}><option value="all">All categories</option>{categoryOptions.map((option) => <option value={option} key={option}>{capitalize(option)}</option>)}</select></label>
        <label>Severity<select value={severity} onChange={(event) => setSeverity(event.target.value)}><option value="all">All severities</option>{Object.keys(severityOrder).map((level) => <option value={level} key={level}>{capitalize(level)}</option>)}</select></label>
        <label>Sort<select value={sortOrder} onChange={(event) => setSortOrder(event.target.value)}><option value="high-low">Highest first</option><option value="low-high">Lowest first</option></select></label>
        <button type="button" className="secondary-button clear-filters" disabled={!activeFilters} onClick={() => { setQuery(""); setCategory("all"); setSeverity("all"); }}>Clear filters</button>
      </div>
      <div className="findings-list">
        {filteredFindings.length
          ? filteredFindings.map(({ finding, index }) => <Finding
            key={finding.id}
            finding={finding}
            index={index}
            fix={fixesByFinding.get(finding.id)}
          />)
          : <div className="result-panel empty-findings"><p className="empty-state">{activeFilters ? "No findings match these filters." : "No findings were reported for this repository."}</p></div>}
      </div>
    </section>

    <section className="section recommendations-section">
      <div className="section-heading"><div><span className="step-number">NEXT</span><h2>Recommendations</h2></div><span className="section-note">Based on generated review suggestions</span></div>
      <div className="result-panel recommendation-list">
        {recommendations.length
          ? recommendations.map((fix) => {
            const findingIndex = report.findings.findIndex((finding) => finding.id === fix.finding_id);
            const level = severityFor(report.findings, fix.finding_id);
            return <article className="recommendation-item" key={fix.finding_id}>
              <div><span className={`severity ${level}`}>{capitalize(level)}</span><strong>{fix.issue}</strong><p>{fix.file}{fix.line ? `:${fix.line}` : ""} · Review before applying</p></div>
              <button className="text-link-button" type="button" onClick={() => navigateToFinding(findingIndex)}>View issue ↓</button>
            </article>;
          })
          : <p className="empty-state">No recommendations were generated.</p>}
      </div>
    </section>

    <section className="section">
      <div className="section-heading"><div><span className="step-number">TESTS</span><h2>Generated test ideas</h2></div>
        <span className="section-note">{report.generated_tests.length} generated</span></div>
      <div className="result-panel generated-test-list">
        {report.generated_tests.length ? report.generated_tests.map((test) => <article className="generated-test" key={`${test.file}-${test.function}`}>
          <div><strong>{test.test_name}()</strong><span>{test.file}:{test.line} · {test.description}</span></div>
          <pre>{test.suggested_test}</pre>
        </article>) : <p className="empty-state">No Python functions were available for generated smoke-test ideas.</p>}
        {report.generated_tests_file && <button type="button" className="text-link generated-tests-download" onClick={() => downloadGeneratedTests(report.id).catch(() => {})}>Download generated pytest file ↓</button>}
      </div>
    </section>
    <section className="section verification-summary">
      <div className="section-heading"><div><span className="step-number">VERIFY</span><h2>Sandbox verification</h2></div><a className="text-link" href="#verification">Open verification logs →</a></div>
      <div className="result-panel verification-summary-card">
        <span className={`status-mark ${verification.status}`}>{verification.status === "passed" ? "✓" : "!"}</span>
        <div><strong>{verificationLabel(verification.status)}</strong><p>{verificationSummary(verification)}</p></div>
        <a href="#verification" className="secondary-button">View details</a>
      </div>
    </section>
  </section>;
}

function Finding({ finding, index, fix }) {
  return <details className="finding-detail" id={`finding-${index}`}>
    <summary>
      <span className={`severity ${finding.severity}`}>{capitalize(finding.severity)}</span>
      <strong>{finding.title}</strong>
      <span className="finding-file">{finding.file}{finding.line ? `:${finding.line}` : ""}</span>
      <span className="finding-category">{capitalize(finding.category)}</span>
      <span className="expand-indicator" aria-hidden="true">⌄</span>
    </summary>
    <div className="finding-detail-body">
      <div><h3>Why it matters</h3><p>{finding.message}</p></div>
      <div><h3>Recommended solution</h3><p>{finding.suggestion || "No recommendation was provided."}</p></div>
      <div><h3>Source context</h3><code className="code-original">{finding.original || "Source context unavailable."}</code></div>
      {fix && <div><h3>Suggested fix · review required</h3><p>{fix.suggested}</p>{fix.original && <code className="code-original">{fix.original}</code>}</div>}
      <div className="finding-meta">Confidence: {finding.confidence || "Not reported"}</div>
    </div>
  </details>;
}

function Metric({ label, value, tone }) {
  return <article className={`dashboard-metric ${tone}`}><span>{label}</span><strong>{value}</strong></article>;
}

function Metadata({ label, value }) {
  return <div className="metadata-item"><span>{label}</span><strong>{value || "Not available"}</strong></div>;
}

function verificationSummary(verification) {
  if (verification.status === "unavailable") return "Docker verification did not run; no successful test result is claimed.";
  return `${verification.tests_passed ?? "—"} passed · ${verification.tests_failed ?? "—"} failed · ${verification.tests_errors ?? "—"} errors`;
}

function severityFor(findings, findingId) {
  return findings.find((finding) => finding.id === findingId)?.severity || "unknown";
}

function capitalize(value) {
  return value ? value[0].toUpperCase() + value.slice(1) : "Unknown";
}
