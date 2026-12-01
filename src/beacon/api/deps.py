"""FastAPI dependencies shared by routers."""

import uuid
from typing import Annotated

from fastapi import Depends, HTTPException, Path, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from beacon.auth import KeyAuthenticator, Principal
from beacon.config import Settings
from beacon.db import Database
from beacon.keys import KeyKind


def get_db(request: Request) -> Database:
    db: Database = request.app.state.db
    return db


def get_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def get_authenticator(request: Request) -> KeyAuthenticator:
    authenticator: KeyAuthenticator = request.app.state.authenticator
    return authenticator


_bearer = HTTPBearer(auto_error=False, description="A read key: `Bearer bcn_r_…`")

UNAUTHORIZED = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="A valid read key is required.",
    headers={"WWW-Authenticate": "Bearer"},
)


async def require_read_access(
    site_id: Annotated[uuid.UUID, Path(description="The site's ID.")],
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    authenticator: Annotated[KeyAuthenticator, Depends(get_authenticator)],
) -> Principal:
    if credentials is None:
        raise UNAUTHORIZED
    principal = await authenticator.authenticate(credentials.credentials, KeyKind.READ)
    if principal is None:
        raise UNAUTHORIZED
    if principal.site_id != site_id:
        # 404, not 403: a valid key for another site must not reveal that this site exists.
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Site not found.")
    return principal


ReadAccess = Annotated[Principal, Depends(require_read_access)]
