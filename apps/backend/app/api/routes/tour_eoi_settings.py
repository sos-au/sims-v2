"""National-admin-only configuration for the outbound Tour EOI feed."""

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from sqlalchemy import or_
from sqlmodel import col, select

from app.api.deps import CurrentUser, SessionDep
from app.core.time import utc_now
from app.models.role_enum import Role as BuiltinRole
from app.models.role_enum import role_id
from app.models.tour_eoi_settings import TourEoiSettingsRead, TourEoiSettingsWrite
from app.models.user import Role, UserCentreRole
from app.services import tour_eoi_settings
from app.services.tour_eoi_credentials import CredentialUnavailable


def _national_admin(db: SessionDep, user: CurrentUser) -> None:
    """Test the specific live, unscoped system grant, not aggregate role names."""
    now = utc_now()
    assignment = db.exec(
        select(UserCentreRole.id)
        .join(Role, col(Role.id) == col(UserCentreRole.role_id))
        .where(
            col(UserCentreRole.user_id) == user.id,
            col(UserCentreRole.centre_id).is_(None),
            ~col(UserCentreRole.all_centres),
            col(UserCentreRole.revoked_at).is_(None),
            col(UserCentreRole.valid_from) <= now,
            or_(col(UserCentreRole.expires_at).is_(None), col(UserCentreRole.expires_at) > now),
            col(Role.id) == role_id(BuiltinRole.NATIONAL_ADMIN),
            col(Role.is_system),
            col(Role.is_national),
            col(Role.is_active),
        )
    ).first()
    if assignment is None:
        raise HTTPException(403, "A national National Admin assignment is required.")


class _SecretSafeRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request: Request):
            try:
                response = await handler(request)
                response.headers["Cache-Control"] = "no-store"
                return response
            except RequestValidationError as exc:
                # FastAPI's ordinary 422 includes the exact input (sometimes
                # the entire body, even if the key itself validated correctly).
                fields = TourEoiSettingsWrite.model_fields
                field = next(
                    (p for err in exc.errors() for p in err.get("loc", ()) if p in fields), None
                )
                detail = f"Invalid feed settings: {field}." if field else "Invalid feed settings."
                raise HTTPException(422, detail) from None

        return handle


router = APIRouter(
    prefix="/tour-eoi",
    tags=["tour-eoi"],
    dependencies=[Depends(_national_admin)],
    route_class=_SecretSafeRoute,
)


@router.get("/settings", response_model=TourEoiSettingsRead)
def get_settings(db: SessionDep) -> TourEoiSettingsRead:
    return tour_eoi_settings.read_settings(db)


@router.put("/settings", response_model=TourEoiSettingsRead)
def put_settings(
    db: SessionDep, user: CurrentUser, body: TourEoiSettingsWrite
) -> TourEoiSettingsRead:
    try:
        return tour_eoi_settings.save_settings(db, body, actor_id=user.id)
    except tour_eoi_settings.InvalidFeedSettings as exc:
        raise HTTPException(422, str(exc)) from None
    except tour_eoi_settings.FeedSettingsConflict:
        raise HTTPException(409, "Settings changed concurrently. Reload and retry.") from None
    except CredentialUnavailable as exc:
        raise HTTPException(503, str(exc)) from None
