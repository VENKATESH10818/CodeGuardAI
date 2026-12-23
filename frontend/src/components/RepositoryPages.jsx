import { useEffect, useState } from "react";
import AnalysisWorkflow from "./AnalysisWorkflow.jsx";
import { getGithubRepositoryMetadata } from "../services/api.js";

export function isValidGithubRepositoryUrl(value) {
  try {
    const url = new URL(value.trim());
    const pathMatch = /^\/([A-Za-z0-9_.-]+)\/([A-Za-z0-9_.-]+)\/?$/.exec(url.pathname);
    return url.protocol === "https:" &&
      ["github.com", "www.github.com"].includes(url.hostname) &&
      (!url.port || url.port === "443") &&
      !url.username && !url.password && !url.search && !url.hash &&
      Boolean(pathMatch) &&
      /^[A-Za-z0-9_.-]+$/.test(pathMatch[1]) &&
      /^[A-Za-z0-9_.-]+$/.test(pathMatch[2].replace(/\.git$/i, ""));
  } catch (error) {
    if (error instanceof TypeError) return false;
    throw error;
  }
}

export function UploadRepositoryPage({
  file,
  inputRef,
  maxUploadMb,
  configLoading,
  configError,
  loading,
  report,
  uploadError,
  analysisError,
  onSelectFile,
  onRemoveFile,
  onSubmit,
}) {
  const [dragging, setDragging] = useState(false);
  const workflowReport = file &&
    report?.source === "zip" &&
    report.repository?.name === file.name.replace(/\.zip$/i, "")
    ? report
    : null;
  const sizeLimit = configLoading ? "Loading upload limit…" : `ZIP · up to ${maxUploadMb} MB`;
  const uploadGuidance = configLoading ? "checking upload limit…" : `max ${maxUploadMb} MB`;

  function openFilePicker() {
    if (inputRef.current) {
      inputRef.current.value = "";
      inputRef.current.click();
    }
  }

  return <>
    <section className="page-intro">
      <div className="eyebrow">REPOSITORY INPUT</div>
      <h1>Upload a repository</h1>
      <p>Choose a ZIP archive to inspect locally and receive a report with rule-based findings and test ideas.</p>
    </section>
    <div className="repository-input-layout">
      <section className="section repository-input-section">
        <div className="section-heading"><div><span className="step-number">01</span><h2>Upload a ZIP archive</h2></div><span className="section-note">{sizeLimit}</span></div>
        <form className="source-card upload-card upload-form" onSubmit={onSubmit}>
          <input
            ref={inputRef}
            className="file-picker"
            type="file"
            accept=".zip,application/zip"
            onChange={(event) => onSelectFile(event.target.files[0] || null)}
          />
          <button
            type="button"
            className={`dropzone upload-dropzone ${dragging ? "dragging" : ""} ${file ? "has-file" : ""}`}
            onClick={openFilePicker}
            onDragOver={(event) => { event.preventDefault(); setDragging(true); }}
            onDragLeave={() => setDragging(false)}
            onDrop={(event) => {
              event.preventDefault();
              setDragging(false);
              onSelectFile(event.dataTransfer.files[0] || null);
            }}
            aria-describedby="upload-guidance"
          >
            <span className="upload-cloud" aria-hidden="true">↥</span>
            <strong>{file ? file.name : "Drag and drop your ZIP here"}</strong>
            <span id="upload-guidance">or browse files · ZIP only · {uploadGuidance}</span>
          </button>
          {file && <div className="selected-file">
            <div><strong>Selected archive</strong><span>{formatBytes(file.size)} · ZIP file</span></div>
            <div className="file-actions">
              <button type="button" className="text-button" onClick={openFilePicker}>Replace</button>
              <button type="button" className="text-button" onClick={onRemoveFile}>Remove</button>
            </div>
          </div>}
          <button className="primary-button full-button analyze-button" disabled={!file || Boolean(uploadError) || Boolean(configError) || loading || configLoading}>
            {loading ? <><span className="spinner" /> Analyzing repository…</> : "Analyze repository"}<span>→</span>
          </button>
        </form>
        {uploadError && <MessageBanner title="Upload validation failed" message={uploadError} tone="error" />}
        {configError && <MessageBanner title="Upload limit unavailable" message={configError} tone="error" />}
        {analysisError && <MessageBanner title="Analysis could not be completed" message={analysisError} tone="error" />}
        {loading && <div className="progress-card" role="status"><div className="progress-line"><span /></div><p>Upload received. The backend is extracting and analyzing the repository.</p></div>}
      </section>
      <aside className="upload-info-panel" aria-labelledby="upload-info-title">
        <div className="upload-info-heading">
          <span className="eyebrow">YOUR ANALYSIS</span>
          <h2 id="upload-info-title">What happens next</h2>
        </div>
        <ol className="upload-info-steps">
          <li><span>01</span><div><strong>Extract archive</strong><p>We validate and unpack the ZIP before scanning.</p></div></li>
          <li><span>02</span><div><strong>Inspect supported code</strong><p>Review Python and Java for common bug and security patterns.</p></div></li>
          <li><span>03</span><div><strong>Review your report</strong><p>Explore findings, recommendations, and generated test ideas.</p></div></li>
        </ol>
        <div className="upload-safety-note">
          <span aria-hidden="true">✓</span>
          <p><strong>Sandboxed verification</strong><span>Tests run in a restricted Docker container when available. Repository code is not executed directly on the host.</span></p>
        </div>
        <div className="upload-info-facts">
          <div><span>Accepted format</span><strong>ZIP archive</strong></div>
          <div><span>Maximum size</span><strong>{maxUploadMb} MB</strong></div>
        </div>
      </aside>
    </div>

    <section className="section capability-section">
      <div className="section-heading"><div><span className="step-number">02</span><h2>Analysis capabilities</h2></div><span className="section-note">Implemented behavior, not planned features</span></div>
      <div className="capability-grid">
        <Capability title="Language & structure detection" text="Identifies supported source files and inspects repository structure and Python/Java symbols." />
        <Capability title="Bug and security patterns" text="Rule-based checks cover Python and Java patterns; results are heuristic and need review." />
        <Capability title="Python test ideas" text="Generates declaration smoke tests for detected public Python functions." />
        <Capability title="Isolated verification" text="Runs pytest in a restricted, network-disabled Docker container when Docker is available." />
      </div>
      <p className="capability-limit">Not provided: general code-quality scores, test coverage measurement, semantic AI review, or automatic patch application. Java receives static inspection only; test generation and execution target Python.</p>
    </section>

    <AnalysisWorkflow report={workflowReport} loading={loading} />
  </>;
}

export function GithubRepositoryPage({
  repositoryUrl,
  setRepositoryUrl,
  loading,
  report,
  analysisError,
  onSubmit,
}) {
  const [metadata, setMetadata] = useState(null);
  const [metadataError, setMetadataError] = useState("");
  const [connectionState, setConnectionState] = useState("waiting");
  const validUrl = isValidGithubRepositoryUrl(repositoryUrl);
  const workflowReport = getMatchingGithubReport(report, repositoryUrl);

  useEffect(() => {
    const trimmedUrl = repositoryUrl.trim();
    if (!trimmedUrl) {
      setMetadata(null);
      setMetadataError("");
      setConnectionState("waiting");
      return undefined;
    }
    if (!isValidGithubRepositoryUrl(trimmedUrl)) {
      setMetadata(null);
      setMetadataError("");
      setConnectionState("invalid");
      return undefined;
    }

    setMetadata(null);
    setMetadataError("");
    setConnectionState("validating");
    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      try {
        const result = await getGithubRepositoryMetadata(trimmedUrl, controller.signal);
        setMetadata(result);
        setConnectionState("ready");
      } catch (problem) {
        if (controller.signal.aborted || problem.name === "AbortError") return;
        setMetadata(null);
        setMetadataError(problem.message || "Could not retrieve repository metadata.");
        setConnectionState("failed");
      }
    }, 350);

    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [repositoryUrl]);

  const displayedState = loading ? "analysis" : analysisError ? "failed" : connectionState;
  return <>
    <section className="page-intro">
      <div className="eyebrow">PUBLIC REPOSITORY</div>
      <h1>Connect GitHub</h1>
      <p>Enter a public GitHub HTTPS repository URL. CodeGuard clones the default branch and analyzes a local copy.</p>
    </section>
    <div className="repository-input-layout">
      <section className="section repository-input-section">
        <div className="section-heading"><div><span className="step-number">01</span><h2>Repository URL</h2></div><span className="section-note">Public HTTPS repositories only</span></div>
        <form className="source-card github-form" onSubmit={onSubmit}>
          <label className="input-label" htmlFor="repo-url">GITHUB HTTPS URL</label>
          <div className={`url-input github-url-input ${repositoryUrl && !validUrl ? "invalid" : ""}`}>
            <span className="github-input-icon" aria-hidden="true">GH</span>
            <input id="repo-url" type="url" autoComplete="url" placeholder="https://github.com/owner/repository" value={repositoryUrl} onChange={(event) => setRepositoryUrl(event.target.value)} aria-describedby="github-url-help" required />
          </div>
          <p className="form-help" id="github-url-help">Example: https://github.com/octocat/Hello-World</p>
          {repositoryUrl && !validUrl && <p className="url-hint" role="alert">Use an HTTPS GitHub URL in the form https://github.com/owner/repository. Private repositories and branch-specific URLs are not supported.</p>}
          <ConnectionStatus state={displayedState} />
          {metadata && <RepositoryMetadata metadata={metadata} />}
          {metadataError && <MessageBanner title="Repository metadata unavailable" message={`${metadataError} You can still attempt analysis if this is an accessible public repository.`} tone="warning" />}
          {analysisError && <MessageBanner title="Analysis could not be completed" message={analysisError} tone="error" />}
          <button className="primary-button full-button analyze-button" disabled={!validUrl || loading}>
            {loading ? <><span className="spinner" /> Cloning and analyzing…</> : "Analyze public repository"}<span>→</span>
          </button>
        </form>
        <p className="privacy-note github-privacy-note">The backend shallow-clones public HTTPS repositories. No GitHub credentials or private repositories are supported.</p>
        {loading && <div className="progress-card" role="status"><div className="progress-line"><span /></div><p>Cloning and analyzing synchronously; detailed per-stage progress is not available.</p></div>}
      </section>
      <aside className="upload-info-panel" aria-labelledby="github-info-title">
        <div className="upload-info-heading">
          <span className="eyebrow">PUBLIC REPOSITORY</span>
          <h2 id="github-info-title">What happens next</h2>
        </div>
        <ol className="upload-info-steps">
          <li><span>01</span><div><strong>Validate the URL</strong><p>We check the link and retrieve the repository’s public metadata.</p></div></li>
          <li><span>02</span><div><strong>Clone the default branch</strong><p>CodeGuard makes a shallow HTTPS clone of the public repository.</p></div></li>
          <li><span>03</span><div><strong>Review your report</strong><p>Explore findings, recommendations, and verification results.</p></div></li>
        </ol>
        <div className="upload-safety-note">
          <span aria-hidden="true">✓</span>
          <p><strong>Public access only</strong><span>No GitHub credentials are used. Private repositories are not supported.</span></p>
        </div>
        <div className="upload-info-facts">
          <div><span>Connection</span><strong>HTTPS</strong></div>
          <div><span>Clone depth</span><strong>Latest commit</strong></div>
        </div>
      </aside>
    </div>
    <AnalysisWorkflow report={workflowReport} loading={loading} />
  </>;
}

function getMatchingGithubReport(report, repositoryUrl) {
  if (!report || report.source !== "github" || !report.repository?.owner || !isValidGithubRepositoryUrl(repositoryUrl)) {
    return null;
  }
  const [, owner, name] = new URL(repositoryUrl.trim()).pathname.split("/");
  return report.repository.owner.toLowerCase() === owner.toLowerCase() &&
    report.repository.name.toLowerCase() === name.replace(/\.git$/i, "").toLowerCase()
    ? report
    : null;
}

function RepositoryMetadata({ metadata }) {
  const properties = [
    ["Repository", metadata.name],
    ["Owner", metadata.owner],
    ["Visibility", metadata.visibility],
    ["Primary language", metadata.primary_language],
    ["Default branch", metadata.default_branch],
    ["Description", metadata.description],
  ];
  return <section className="repository-metadata" aria-label="GitHub repository metadata">
    <div className="metadata-heading"><span className="online-dot" /><strong>Repository ready</strong></div>
    <div className="metadata-grid">{properties.map(([label, value]) => <div className="metadata-item" key={label}>
      <span>{label}</span><strong>{value || "Not reported by GitHub"}</strong>
    </div>)}</div>
    {metadata.url && <a href={metadata.url} target="_blank" rel="noreferrer" className="text-link">Open repository on GitHub ↗</a>}
  </section>;
}

function ConnectionStatus({ state }) {
  const messages = {
    waiting: ["Waiting for URL", "Enter a public GitHub repository URL to begin."],
    invalid: ["URL needs attention", "Correct the URL format before starting analysis."],
    validating: ["Validating repository", "Retrieving public repository metadata from GitHub."],
    ready: ["Repository ready", "Metadata retrieved. Ready to start analysis."],
    analysis: ["Analysis in progress", "Cloning the repository and running the analysis pipeline."],
    failed: ["Connection failed", "Check the repository URL and GitHub availability."],
  };
  const [title, description] = messages[state];
  return <div className={`connection-status ${state}`} role="status">
    <span className="connection-indicator" /><div><strong>{title}</strong><span>{description}</span></div>
  </div>;
}

function Capability({ title, text }) {
  return <article className="capability-card"><span className="capability-check">✓</span><div><strong>{title}</strong><p>{text}</p></div></article>;
}

function MessageBanner({ title, message, tone }) {
  return <div className={`message-banner ${tone}`} role={tone === "error" ? "alert" : "status"}>
    <strong>{title}</strong><p>{message}</p>
  </div>;
}

function formatBytes(bytes) {
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}
