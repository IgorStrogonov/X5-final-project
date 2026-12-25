from typing import Annotated
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from app.services.auth import Principal, unauthorized

bearer = HTTPBearer(auto_error=False)

async def active_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> Principal:
    if credentials is None:
        raise unauthorized()
    return await request.app.state.auth.authenticate(credentials.credentials)

ActiveUser = Annotated[Principal, Depends(active_user)]
