import secrets
import os
import zipfile

import httpx
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse

from app.models.schemas import (
    ChangePasswordRequest, DemoLogin, GithubSubmission, LoginRequest,
    LogoutRequest, PasswordResetConfirm, PasswordResetRequest, RefreshRequest, RegisterRequest,
)
from app.services.auth_service import (
    authenticate_user, change_password, create_access_token, create_refresh_token,
    confirm_password_reset, create_password_reset_token, create_user, get_current_user,
    refresh_session, revoke_refresh_token,
)
from app.services.analysis_service import (
    MAX_UPLOAD_MB, GitHubMetadataError, GitHubMetadataNotFound, analyze_github,
    analyze_zip, fetch_github_repository_metadata, generated_tests_path, get_analysis,
    list_analyses, list_analysis_summaries, proposed_patches_path, report_path,
)
from app.services.repository_processor import RepositoryError

router = APIRouter(prefix="/api")


@router.get("/config")
def application_config() -> dict[str, int]:
    return {"max_upload_mb": MAX_UPLOAD_MB}


@router.post("/auth/demo")
def demo_login(request: DemoLogin) -> dict:
    if os.getenv("CODEGUARD_ENABLE_DEMO_LOGIN", "false").lower() != "true":
        raise HTTPException(status_code=403, detail="Demo login is disabled.")
    user = create_user(request.username, "demo-" + secrets.token_urlsafe(24))
    return {"access_token": create_access_token(user), "token_type": "bearer",
            "username": user["username"], "mode": "demo"}


@router.post("/auth/register")
def register(request: RegisterRequest) -> dict:
    user = create_user(request.username, request.password)
    return {
        "access_token": create_access_token(user),
        "refresh_token": create_refresh_token(user),
        "token_type": "bearer",
        "user": user,
    }


@router.post("/auth/login")
def login(request: LoginRequest) -> dict:
    user = authenticate_user(request.username, request.password)
    return {
        "access_token": create_access_token(user),
        "refresh_token": create_refresh_token(user),
        "token_type": "bearer",
        "user": user,
    }


@router.post("/auth/refresh")
def refresh(request: RefreshRequest) -> dict:
    return refresh_session(request.refresh_token)


@router.post("/auth/logout")
def logout(request: LogoutRequest, user: dict = Depends(get_current_user)) -> dict:
    if request.refresh_token:
        revoke_refresh_token(request.refresh_token, user["id"])
    return {"status": "logged_out"}


@router.post("/auth/change-password")
def change_account_password(
    request: ChangePasswordRequest,
    user: dict = Depends(get_current_user),
) -> dict:
    change_password(user["id"], request.current_password, request.new_password)
    return {"status": "password_changed"}


@router.post("/auth/password-reset/request")
def password_reset_request(request: PasswordResetRequest) -> dict:
    token = create_password_reset_token(request.username)
    response = {"status": "If the account exists, a reset token has been issued."}
    if os.getenv("CODEGUARD_ENV", "development").lower() != "production" and token:
        response["reset_token"] = token
    return response


@router.post("/auth/password-reset/confirm")
def password_reset_confirm(request: PasswordResetConfirm) -> dict:
    confirm_password_reset(request.token, request.new_password)
    return {"status": "password_reset"}


@router.get("/auth/me")
def auth_me(user: dict = Depends(get_current_user)) -> dict:
    return user


@router.post("/analyze/upload")
async def upload_repository(
    file: UploadFile = File(...),
    user: dict = Depends(get_current_user),
) -> dict:
    if not file.filename or not file.filename.lower().endswith(".zip"):
        raise HTTPException(status_code=415, detail="Upload a .zip archive.")
    contents = await file.read(MAX_UPLOAD_MB * 1024 * 1024 + 1)
    try:
        return analyze_zip(contents, file.filename, user["id"])
    except zipfile.BadZipFile as error:
        raise HTTPException(status_code=400, detail="The uploaded file is not a valid ZIP archive.") from error
    except RepositoryError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.post("/analyze/github")
def github_repository(request: GithubSubmission, user: dict = Depends(get_current_user)) -> dict:
    try:
        return analyze_github(request.url, user["id"])
    except RepositoryError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.get("/github/metadata")
def github_repository_metadata(
    url: str = Query(min_length=1, max_length=500),
    user: dict = Depends(get_current_user),
) -> dict:
    try:
        return fetch_github_repository_metadata(url)
    except RepositoryError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except GitHubMetadataNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except GitHubMetadataError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error
    except httpx.RequestError as error:
        raise HTTPException(
            status_code=502,
            detail="Could not connect to GitHub to retrieve repository metadata.",
        ) from error


@router.get("/analyses")
def analyses(user: dict = Depends(get_current_user)) -> list[dict]:
    return list_analyses(user["id"])


@router.get("/analyses/history")
def analysis_history(user: dict = Depends(get_current_user)) -> list[dict]:
    return list_analysis_summaries(user["id"])


@router.get("/analyses/{analysis_id}/status")
def analysis_status(analysis_id: str, user: dict = Depends(get_current_user)) -> dict:
    report = get_analysis(analysis_id, user["id"])
    if report is None:
        raise HTTPException(status_code=404, detail="Analysis not found.")
    return {"id": analysis_id, "status": report["status"], "created_at": report["created_at"]}


@router.get("/analyses/{analysis_id}")
def analysis_result(analysis_id: str, user: dict = Depends(get_current_user)) -> dict:
    report = get_analysis(analysis_id, user["id"])
    if report is None:
        raise HTTPException(status_code=404, detail="Analysis not found.")
    return report


@router.get("/analyses/{analysis_id}/report/{extension}")
def download_report(
    analysis_id: str,
    extension: str,
    user: dict = Depends(get_current_user),
) -> FileResponse:
    path = report_path(analysis_id, extension, user["id"])
    if path is None:
        if extension not in {"json", "md", "html"}:
            raise HTTPException(status_code=400, detail="Choose json, md, or html report format.")
        raise HTTPException(status_code=404, detail="Report not found.")
    media_type = {"json": "application/json", "md": "text/markdown", "html": "text/html"}[extension]
    return FileResponse(path, media_type=media_type, filename=f"codeguard-report.{extension}")


@router.get("/analyses/{analysis_id}/generated-tests")
def download_generated_tests(
    analysis_id: str,
    user: dict = Depends(get_current_user),
) -> FileResponse:
    path = generated_tests_path(analysis_id, user["id"])
    if path is None:
        raise HTTPException(status_code=404, detail="Generated tests not found.")
    return FileResponse(path, media_type="text/x-python", filename=path.name)


@router.get("/analyses/{analysis_id}/patches")
def download_proposed_patches(
    analysis_id: str,
    user: dict = Depends(get_current_user),
) -> FileResponse:
    path = proposed_patches_path(analysis_id, user["id"])
    if path is None:
        raise HTTPException(status_code=404, detail="Proposed patches not found.")
    return FileResponse(path, media_type="application/json", filename=path.name)
