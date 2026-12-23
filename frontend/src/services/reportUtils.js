export function reportSourceLabel(source) {
  if (source === "github") return "GitHub";
  if (source === "zip") return "ZIP upload";
  return "Source not recorded";
}

export function formatTimestamp(value) {
  if (!value) return "Not available";
  const timestamp = new Date(value);
  return Number.isNaN(timestamp.getTime()) ? "Not available" : timestamp.toLocaleString();
}

export function verificationLabel(status) {
  const labels = {
    passed: "Passed",
    failed: "Failed",
    timeout: "Timed out",
    error: "Error",
    unavailable: "Unavailable",
  };
  return labels[status] || "Not reported";
}

export function testCount(value) {
  return Number.isInteger(value) ? value : "—";
}
