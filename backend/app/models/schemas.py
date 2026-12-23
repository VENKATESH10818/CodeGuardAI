from pydantic import BaseModel, Field


class Finding(BaseModel):
    id: str
    category: str
    severity: str
    title: str
    file: str
    line: int
    message: str
    original: str
    suggestion: str
    confidence: str


class GithubSubmission(BaseModel):
    url: str = Field(min_length=1, max_length=500)


class DemoLogin(BaseModel):
    username: str = Field(min_length=1, max_length=100)


class RegisterRequest(BaseModel):
    username: str = Field(min_length=3, max_length=100)
    password: str = Field(min_length=8, max_length=128)


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=128)


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=20, max_length=512)


class LogoutRequest(BaseModel):
    refresh_token: str | None = Field(default=None, max_length=512)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class PasswordResetRequest(BaseModel):
    username: str = Field(min_length=3, max_length=100)


class PasswordResetConfirm(BaseModel):
    token: str = Field(min_length=20, max_length=512)
    new_password: str = Field(min_length=8, max_length=128)
