from typing import Optional
from fastapi import Security, HTTPException, status
from fastapi.security import APIKeyHeader, HTTPBearer, HTTPAuthorizationCredentials
from ..config import Config

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)
bearer_scheme = HTTPBearer(auto_error=False)


def verify_admin_access(
    api_key: Optional[str] = Security(api_key_header),
    credentials: Optional[HTTPAuthorizationCredentials] = Security(bearer_scheme)
) -> bool:
    """
    Dependency that enforces administrative authentication for state-mutating actions
    (bot start, stop, pause, resume, and risk config adjustments).

    When API_AUTH_ENABLED is false (default for local development and demo testing),
    requests pass through seamlessly.
    When API_AUTH_ENABLED is true, requests require a matching X-API-Key or Bearer token.
    """
    config = Config()
    if not config.API_AUTH_ENABLED:
        return True

    expected_key = config.API_SECRET_KEY or config.ADMIN_TOKEN
    provided_key = api_key or (credentials.credentials if credentials else None)

    if not provided_key or provided_key != expected_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unauthorized: Valid X-API-Key or Bearer token required for mutating administrative actions.",
            headers={"WWW-Authenticate": "Bearer"}
        )

    return True

