import json
import os

import httpx

from app.models.schemas import Finding

DEFAULT_MODEL = "gpt-4o-mini"


def review_findings(findings: list[Finding], sources: dict[str, str]) -> dict:
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    model = os.getenv("CODEGUARD_LLM_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL
    if not api_key:
        return {
            "enabled": False,
            "model": model,
            "status": "unconfigured",
            "message": "Set OPENAI_API_KEY to enable LLM-assisted review.",
            "reviews": [],
        }

    payload_findings = []
    for finding in findings[:20]:
        source = sources.get(finding.file, "")
        context = "\n".join(source.splitlines()[max(0, finding.line - 4):finding.line + 3])
        payload_findings.append({
            "finding_id": finding.id,
            "title": finding.title,
            "category": finding.category,
            "severity": finding.severity,
            "message": finding.message,
            "file": finding.file,
            "line": finding.line,
            "context": context,
        })

    if not payload_findings:
        return {
            "enabled": True,
            "model": model,
            "status": "completed",
            "message": "No findings required LLM review.",
            "reviews": [],
        }

    prompt = (
        "Review these code-analysis findings. Return JSON only with this shape: "
        '{"reviews":[{"finding_id":"...","is_likely_valid":true,"refined_message":"...",'
        '"suggested_fix":"...","confidence":"high|medium|low"}]}. '
        "Do not invent findings. Keep fixes concise and review-oriented."
    )
    try:
        response = httpx.post(
            os.getenv("CODEGUARD_LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/") + "/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": model,
                "temperature": 0,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": prompt},
                    {"role": "user", "content": json.dumps(payload_findings)},
                ],
            },
            timeout=float(os.getenv("CODEGUARD_LLM_TIMEOUT", "30")),
        )
        response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"]
        parsed = json.loads(content)
        reviews = parsed.get("reviews")
        if not isinstance(reviews, list):
            raise ValueError("LLM response did not contain a reviews list")
        return {
            "enabled": True,
            "model": model,
            "status": "completed",
            "message": "LLM review completed.",
            "reviews": reviews[:20],
        }
    except (httpx.HTTPError, KeyError, TypeError, ValueError, json.JSONDecodeError) as error:
        return {
            "enabled": True,
            "model": model,
            "status": "failed",
            "message": f"LLM review unavailable: {type(error).__name__}",
            "reviews": [],
        }


def apply_llm_reviews(findings: list[Finding], llm_review: dict) -> None:
    reviews = {review["finding_id"]: review for review in llm_review.get("reviews", [])
               if isinstance(review, dict) and isinstance(review.get("finding_id"), str)}
    for finding in findings:
        review = reviews.get(finding.id)
        if not review:
            continue
        if review.get("is_likely_valid") is False:
            continue
        refined_message = review.get("refined_message")
        suggested_fix = review.get("suggested_fix")
        confidence = review.get("confidence")
        if isinstance(refined_message, str) and refined_message.strip():
            finding.message = refined_message.strip()
        if isinstance(suggested_fix, str) and suggested_fix.strip():
            finding.suggestion = suggested_fix.strip()
        if confidence in {"high", "medium", "low"}:
            finding.confidence = confidence
