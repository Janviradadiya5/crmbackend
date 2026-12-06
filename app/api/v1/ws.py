from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
import uuid
import jwt
from app.core.config import settings
from app.db.session import AsyncSessionLocal
from app.models.user import User
from app.services.websocket_manager import manager
from sqlalchemy import select

router = APIRouter(prefix="/ws", tags=["WebSockets"])

async def get_user_from_token(token: str) -> User | None:
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=["HS256"])
        
        # Check token type - only access tokens allowed for WebSocket
        token_type = payload.get("type")
        if token_type != "access":
            return None
        
        user_id = payload.get("sub")
        if user_id is None:
            return None
        
        async with AsyncSessionLocal() as db:
            stmt = select(User).where(
                User.id == uuid.UUID(user_id),
                User.is_active == True,
                User.is_deleted == False
            )
            result = await db.execute(stmt)
            return result.scalars().first()
    except Exception:
        return None

@router.websocket("/notifications")
async def websocket_endpoint(
    websocket: WebSocket,
    token: str = Query(...)
):
    user = await get_user_from_token(token)
    if not user:
        await websocket.close(code=1008)
        return
        
    tenant_id = str(user.tenant_id)
    user_id = str(user.id)
    
    await manager.connect(websocket, tenant_id, user_id)
    try:
        while True:
            # Keep connection open, client might send pings
            data = await websocket.receive_text()
            if data == "ping":
                await websocket.send_text("pong")
    except WebSocketDisconnect:
        manager.disconnect(websocket, tenant_id, user_id)
