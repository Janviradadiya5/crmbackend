from pydantic import BaseModel
from typing import Optional


class Token(BaseModel):
    access_token: str
    refresh_token: Optional[str] = None
    token_type: str

class AccessToken(BaseModel):
    """Returned by the /refresh endpoint — only a new access token."""
    access_token: str
    token_type: str

class TokenPayload(BaseModel):
    sub: str | None = None
    tenant_id: str | None = None
    role_id: str | None = None
    type: str | None = None

class RefreshRequest(BaseModel):
    refresh_token: str

class TwoFactorSetupResponse(BaseModel):
    """Returned by /2fa/setup — contains the TOTP secret and provisioning URI."""
    totp_secret: str          # Base32 secret (store securely, shown once)
    provisioning_uri: str     # otpauth:// URI for QR code rendering

class TwoFactorVerifyRequest(BaseModel):
    """Sent by frontend to /2fa/verify after the user enters their TOTP code."""
    temp_token: str           # Short-lived token returned by /login
    totp_code: str            # 6-digit code from authenticator app
