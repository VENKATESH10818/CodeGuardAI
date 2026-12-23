const workflowSteps = [
  "Repository extraction",
  "Code analysis",
  "Issue detection",
  "Test generation",
  "Sandbox verification",
  "Report generation",
];

export default function AnalysisWorkflow({ report, loading }) {
  const verificationStatus = report?.verification?.status;
  const steps = workflowSteps.map((label, index) => {
    if (!report || loading) return { label, status: "pending" };
    if (index === 4) return { label, status: verificationStatus || "unavailable" };
    return { label, status: "completed" };
  });

  return <section className="section workflow-section" aria-labelledby="workflow-title">
    <div className="section-heading">
      <div><span className="step-number">WORKFLOW</span><h2 id="workflow-title">Analyze → detect → verify → report</h2></div>
      <span className={`workflow-state ${loading ? "in-progress" : report ? "complete" : "idle"}`}>
        {loading ? "Analysis in progress" : report ? "Analysis completed" : "Ready to analyze"}
      </span>
    </div>
    <ol className="workflow-steps">
      {steps.map((step, index) => <li className={`workflow-step ${step.status}`} key={step.label}>
        <span className="workflow-index">{index + 1}</span>
        <span>{step.label}</span>
        <small>{workflowStatusLabel(step.status)}</small>
      </li>)}
    </ol>
    {loading && <p className="workflow-note">Analysis runs synchronously. The server does not provide per-stage progress events.</p>}
  </section>;
}

function workflowStatusLabel(status) {
  if (status === "completed" || status === "passed") return "Complete";
  if (status === "failed") return "Failed";
  if (status === "timeout") return "Timed out";
  if (status === "error") return "Error";
  if (status === "unavailable") return "Unavailable";
  return "Waiting";
}
