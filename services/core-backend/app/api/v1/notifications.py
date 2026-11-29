from typing import List
from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.db.base import get_db
from app.db.models import Notification, typeNotif
from app.schemas.notification import NotificationResponse, SendNotificationRequest
from app.api.deps import get_current_entity, require_roles, AuthenticatedEntity
from app.core.exceptions import SmartCampusException

router = APIRouter(prefix="/notifications", tags=["Notifications"])

@router.get("", response_model=List[NotificationResponse], summary="Consulter les notifications de l'utilisateur")
async def list_notifications(
    entity: AuthenticatedEntity = Depends(get_current_entity),
    db: AsyncSession = Depends(get_db)
):
    if entity.is_visitor:
        return []

    stmt = select(Notification).where(
        Notification.utilisateur_id == entity.user_id
    ).order_by(Notification.dateEnvoi.desc())
    res = await db.execute(stmt)
    return res.scalars().all()

@router.patch("/{notif_id}/read", summary="Marquer une notification comme lue")
async def mark_as_read(
    notif_id: int,
    entity: AuthenticatedEntity = Depends(get_current_entity),
    db: AsyncSession = Depends(get_db)
):
    stmt = select(Notification).where(
        Notification.id == notif_id,
        Notification.utilisateur_id == entity.user_id
    )
    res = await db.execute(stmt)
    notif = res.scalar_one_or_none()
    if not notif:
        raise SmartCampusException(404, "NOTIF_001", "Notification introuvable")

    notif.estLue = True
    await db.commit()
    return {"status": "success", "message": "Notification marquée comme lue"}

@router.post("/send", summary="Envoyer une notification ciblée (Responsable)")
async def send_notification(
    req: SendNotificationRequest,
    entity: AuthenticatedEntity = Depends(require_roles("R")),
    db: AsyncSession = Depends(get_db)
):
    notif = Notification(
        utilisateur_id=req.utilisateur_id,
        type=req.type,
        contenu=req.contenu
    )
    db.add(notif)
    await db.commit()
    return {"status": "success", "message": "Notification envoyée"}
