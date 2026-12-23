import { useEffect, useRef, useState } from "react";
import {
  analyzeGithub,
  analyzeZip,
  getAppConfig,
  getAnalysis,
  getCurrentUser,
  logoutSession,
  refreshSession,
  listAnalyses,
  login,
  register,
} from "./services/api.js";
import AnalysisHistoryPage from "./components/AnalysisHistoryPage.jsx";
import AnalysisResultsPage from "./components/AnalysisResultsPage.jsx";
import AnalysisWorkflow from "./components/AnalysisWorkflow.jsx";
import OverviewPage from "./components/OverviewPage.jsx";
import {
  GithubRepositoryPage,
  isValidGithubRepositoryUrl,
  UploadRepositoryPage,
} from "./components/RepositoryPages.jsx";
import VerificationLogsPage from "./components/VerificationLogsPage.jsx";

const pages = {
  overview: "Overview",
  upload: "Upload Repository",
  github: "GitHub Repository",
  history: "Analysis History",
  results: "Analysis Results",
  verification: "Verification Logs",
};

const navigation = [
  ["overview", "◫"],
  ["upload", "↑"],
  ["github", "GH"],
  ["history", "◷"],
  ["results", "◉"],
  ["verification", "▤"],
];

function sectionFromHash() {
  const section = window.location.hash.slice(1);
  return Object.prototype.hasOwnProperty.call(pages, section) ? section : "overview";
}

function App() {
  const [authLoading, setAuthLoading] = useState(true);
  const [user, setUser] = useState(null);
  const [authMode, setAuthMode] = useState("login");
  const [authUsername, setAuthUsername] = useState("");
  const [authPassword, setAuthPassword] = useState("");
  const [authError, setAuthError] = useState("");
  const [authSubmitting, setAuthSubmitting] = useState(false);
  const [activeSection, setActiveSection] = useState(sectionFromHash);
  const [report, setReport] = useState(null);
  const [history, setHistory] = useState([]);
  const [historyLoading, setHistoryLoading] = useState(true);
  const [historyError, setHistoryError] = useState("");
  const [reportError, setReportError] = useState("");
  const [reportLoadingId, setReportLoadingId] = useState("");
  const [file, setFile] = useState(null);
  const [uploadError, setUploadError] = useState("");
  const [maxUploadMb, setMaxUploadMb] = useState(50);
  const [configLoading, setConfigLoading] = useState(true);
  const [configError, setConfigError] = useState("");
  const [repositoryUrl, setRepositoryUrl] = useState("");
  const [analysisLoading, setAnalysisLoading] = useState(false);
  const [analysisError, setAnalysisError] = useState("");
  const inputRef = useRef(null);

  useEffect(() => {
    if (!localStorage.getItem("codeguard_access_token")) {
      setAuthLoading(false);
      return;
    }
    getCurrentUser()
      .then(setUser)
      .catch(async () => {
        try {
          setUser(await refreshSession());
        } catch {
          localStorage.removeItem("codeguard_access_token");
          localStorage.removeItem("codeguard_refresh_token");
          setUser(null);
        }
      })
      .finally(() => setAuthLoading(false));
  }, []);

  async function submitAuthentication(event) {
    event.preventDefault();
    setAuthSubmitting(true);
    setAuthError("");
    try {
      const result = authMode === "login"
        ? await login(authUsername, authPassword)
        : await register(authUsername, authPassword);
      localStorage.setItem("codeguard_access_token", result.access_token);
      localStorage.setItem("codeguard_refresh_token", result.refresh_token);
      setUser(result.user);
      setAuthPassword("");
    } catch (problem) {
      setAuthError(problem.message || "Authentication failed.");
    } finally {
      setAuthSubmitting(false);
    }
  }

  async function logout() {
    await logoutSession();
    setUser(null);
    setReport(null);
    setHistory([]);
    setActiveSection("overview");
  }

  useEffect(() => {
    function updateActiveSection() {
      setActiveSection(sectionFromHash());
    }

    window.addEventListener("hashchange", updateActiveSection);
    return () => window.removeEventListener("hashchange", updateActiveSection);
  }, []);

  useEffect(() => {
    window.scrollTo({ top: 0, behavior: "smooth" });
  }, [activeSection]);

  useEffect(() => {
    if (!user) return undefined;
    let cancelled = false;
    listAnalyses()
      .then(async (reports) => {
        if (!Array.isArray(reports)) throw new Error("The backend returned an invalid analysis history.");
        if (cancelled) return;
        setHistory((current) => {
          const merged = [...current, ...reports.filter((item) => !current.some((saved) => saved.id === item.id))];
          return merged.sort((left, right) => new Date(right.created_at) - new Date(left.created_at)).slice(0, 30);
        });
        if (reports[0]) {
          setReportLoadingId(reports[0].id);
          try {
            const latestReport = await getAnalysis(reports[0].id);
            if (!cancelled) setReport((current) => current || latestReport);
          } catch (problem) {
            if (!cancelled) setReportError(problem.message || "The latest saved report could not be opened.");
          } finally {
            if (!cancelled) setReportLoadingId("");
          }
        }
      })
      .catch((problem) => {
        if (!cancelled) setHistoryError(problem.message || "Could not load saved analyses.");
      })
      .finally(() => {
        if (!cancelled) setHistoryLoading(false);
      });

    getAppConfig()
      .then((config) => {
        if (!Number.isInteger(config.max_upload_mb) || config.max_upload_mb <= 0) {
          throw new Error("The backend returned an invalid upload limit.");
        }
        if (!cancelled) {
          setMaxUploadMb(config.max_upload_mb);
          setConfigError("");
        }
      })
      .catch((problem) => {
        if (!cancelled) setConfigError(problem.message || "Could not load upload limits from the backend.");
      })
      .finally(() => {
        if (!cancelled) setConfigLoading(false);
      });

    return () => { cancelled = true; };
  }, [user]);

  useEffect(() => {
    if (!configLoading && file && file.size > maxUploadMb * 1024 * 1024) {
      setFile(null);
      setUploadError(`This archive exceeds the backend limit of ${maxUploadMb} MB.`);
      if (inputRef.current) inputRef.current.value = "";
    }
  }, [file, maxUploadMb, configLoading]);

  function selectZip(candidate) {
    setAnalysisError("");
    if (!candidate) {
      setFile(null);
      setUploadError("");
      return;
    }
    if (!candidate.name.toLowerCase().endsWith(".zip")) {
      setFile(null);
      setUploadError("Choose a ZIP archive (.zip) to continue.");
      if (inputRef.current) inputRef.current.value = "";
      return;
    }
    if (!configLoading && candidate.size > maxUploadMb * 1024 * 1024) {
      setFile(null);
      setUploadError(`This archive exceeds the backend limit of ${maxUploadMb} MB.`);
      if (inputRef.current) inputRef.current.value = "";
      return;
    }
    setFile(candidate);
    setUploadError("");
  }

  async function runAnalysis(task) {
    setAnalysisLoading(true);
    setAnalysisError("");
    try {
      const nextReport = await task();
      setReport(nextReport);
      setHistory((current) => [summarizeReport(nextReport), ...current.filter((item) => item.id !== nextReport.id)].slice(0, 30));
      setReportError("");
      window.location.hash = "results";
    } catch (problem) {
      setAnalysisError(problem.message || "Analysis failed. Check that the backend is running.");
    } finally {
      setAnalysisLoading(false);
    }
  }

  function submitZip(event) {
    event.preventDefault();
    if (file && !uploadError && !configLoading && !configError) {
      runAnalysis(() => analyzeZip(file));
    }
  }

  function submitGithub(event) {
    event.preventDefault();
    if (isValidGithubRepositoryUrl(repositoryUrl)) {
      runAnalysis(() => analyzeGithub(repositoryUrl.trim()));
    }
  }

  async function openReport(savedReport) {
    setReportLoadingId(savedReport.id);
    setReportError("");
    try {
      const fullReport = report?.id === savedReport.id
        ? report
        : Array.isArray(savedReport.findings) ? savedReport : await getAnalysis(savedReport.id);
      setReport(fullReport);
      window.location.hash = "results";
    } catch (problem) {
      setReportError(problem.message || "The saved report could not be opened.");
    } finally {
      setReportLoadingId("");
    }
  }

  const activePage = pages[activeSection] || pages.overview;
  if (authLoading) {
    return <div className="auth-screen"><div className="auth-card"><span className="auth-logo">C</span><p>Checking your session…</p></div></div>;
  }
  if (!user) {
    return <div className="auth-screen">
      <div className="auth-card">
        <div className="auth-brand"><span className="brand-icon">C</span><span>codeguard<span className="brand-ai">.ai</span></span></div>
        <div className="auth-heading">
          <div className="eyebrow">SECURE WORKSPACE</div>
          <h1>{authMode === "login" ? "Welcome back" : "Create your account"}</h1>
          <p>{authMode === "login" ? "Sign in to access your private analysis history." : "Register to create and manage private repository reports."}</p>
        </div>
        <form onSubmit={submitAuthentication} className="auth-form">
          <label>USERNAME<input value={authUsername} onChange={(event) => setAuthUsername(event.target.value)} minLength={3} maxLength={100} autoComplete="username" required /></label>
          <label>PASSWORD<input type="password" value={authPassword} onChange={(event) => setAuthPassword(event.target.value)} minLength={8} maxLength={128} autoComplete={authMode === "login" ? "current-password" : "new-password"} required /></label>
          {authError && <div className="auth-error" role="alert">{authError}</div>}
          <button className="primary-button full-button" type="submit" disabled={authSubmitting}>
            {authSubmitting ? "Please wait…" : authMode === "login" ? "Sign in" : "Create account"}
          </button>
        </form>
        <button type="button" className="auth-switch" onClick={() => {
          setAuthMode((current) => current === "login" ? "register" : "login");
          setAuthError("");
        }}>
          {authMode === "login" ? "New to CodeGuard? Create an account" : "Already registered? Sign in"}
        </button>
      </div>
    </div>;
  }
  return <div className="app-shell">
    <aside className="sidebar">
      <a className="brand" href="#overview" aria-label="CodeGuard AI overview">
        <span className="brand-icon">C</span><span>codeguard<span className="brand-ai">.ai</span></span>
      </a>
      <div className="side-caption">WORKSPACE</div>
      <nav aria-label="Workspace">
        {navigation.map(([page, icon]) => <a
          className={`nav-item ${activeSection === page ? "active" : ""}`}
          href={`#${page}`}
          aria-current={activeSection === page ? "page" : undefined}
          key={page}
        >
          <span className={page === "github" ? "github-nav-icon" : ""}>{icon}</span>{pages[page]}
        </a>)}
      </nav>
      <div className="sidebar-bottom"><span className="online-dot" /> Local analysis engine <span className="version">v1.0</span></div>
    </aside>

    <main className="main-content">
      <header className="topbar">
        <div className="breadcrumb">Workspace <span>/</span> {activePage}</div>
        <div className="topbar-user">
          <div className="local-badge"><span className="online-dot" /> {user.username}</div>
          <button type="button" className="logout-button" onClick={logout}>Sign out</button>
        </div>
      </header>
      <div className="page-content">
        {analysisLoading && !["upload", "github"].includes(activeSection) && <div className="progress-card global-analysis-progress" role="status">
          <div className="progress-line"><span /></div><p>Analysis is in progress. The previous completed report remains visible until the new report is ready; detailed per-stage progress is unavailable.</p>
        </div>}
        {analysisError && !["upload", "github"].includes(activeSection) && <div className="message-banner error" role="alert"><strong>Latest analysis failed</strong><p>{analysisError}</p></div>}
        {activeSection === "overview" && <OverviewPage
          reports={history}
          historyLoading={historyLoading}
          historyError={historyError}
          openingId={reportLoadingId}
          onOpenReport={openReport}
        />}
        {activeSection === "upload" && <UploadRepositoryPage
          file={file}
          inputRef={inputRef}
          maxUploadMb={maxUploadMb}
          configLoading={configLoading}
          configError={configError}
          loading={analysisLoading}
          report={report}
          uploadError={uploadError}
          analysisError={analysisError}
          onSelectFile={selectZip}
          onRemoveFile={() => { selectZip(null); if (inputRef.current) inputRef.current.value = ""; }}
          onSubmit={submitZip}
        />}
        {activeSection === "github" && <GithubRepositoryPage
          repositoryUrl={repositoryUrl}
          setRepositoryUrl={(value) => { setRepositoryUrl(value); setAnalysisError(""); }}
          loading={analysisLoading}
          report={report}
          analysisError={analysisError}
          onSubmit={submitGithub}
        />}
        {activeSection === "history" && <AnalysisHistoryPage
          reports={history}
          loading={historyLoading}
          error={historyError}
          openError={reportError}
          openingId={reportLoadingId}
          onOpenReport={openReport}
        />}
        {activeSection === "results" && <>
          {report
            ? <AnalysisResultsPage key={report.id} report={report} loading={analysisLoading} />
            : <AnalysisResultsEmpty loading={historyLoading || Boolean(reportLoadingId)} error={reportError || historyError} />}
        </>}
        {activeSection === "verification" && <VerificationLogsPage report={report} />}
        <footer>CodeGuard AI <span>·</span> Local-first repository analysis <span>·</span> Findings are heuristic signals, not a security certification.</footer>
      </div>
    </main>
  </div>;
}

function AnalysisResultsEmpty({ loading, error }) {
  return <section className="results-empty-state">
    <div className="empty-state-mark" aria-hidden="true">⌕</div>
    <div className="eyebrow">YOUR PROJECT, UNDERSTOOD</div>
    <h1>Analysis results will appear here</h1>
    <p>Upload a ZIP archive or connect a public GitHub repository to inspect supported code, review findings, and see sandbox verification results.</p>
    {loading && <div className="progress-card" role="status"><div className="progress-line"><span /></div><p>Checking for saved reports…</p></div>}
    {error && <div className="message-banner error" role="alert"><strong>Saved report unavailable</strong><p>{error}</p></div>}
    <div className="empty-state-actions"><a className="primary-button" href="#upload">Upload a ZIP repository →</a><a className="secondary-button" href="#github">Connect GitHub →</a></div>
    <AnalysisWorkflow report={null} loading={false} />
  </section>;
}

function summarizeReport(report) {
  return {
    id: report.id,
    status: report.status,
    created_at: report.created_at,
    source: report.source,
    repository: {
      name: report.repository.name,
      owner: report.repository.owner,
      languages: report.repository.languages,
      files_analyzed: report.repository.files_analyzed,
    },
    summary: report.summary,
    findings_count: report.findings.length,
    verification: { status: report.verification.status },
  };
}

export default App;
