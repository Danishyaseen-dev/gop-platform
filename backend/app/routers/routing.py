"""
Route planning API.

The routing engine is called SERVER-SIDE (see services/routing.py) so the
browser only ever talks to our own origin — the CSP stays tight (connect-src
'self'), there are no CORS problems, and an API key (if ever configured) is
never exposed to the client.
"""
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from ..config import settings
from ..models import User
from ..security import current_user
from ..services import routing as routing_svc

router = APIRouter(prefix="/api/routing", tags=["routing"])


class WayPoint(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class RouteRequest(BaseModel):
    waypoints: list[WayPoint] = Field(min_length=2, max_length=25)
    alternatives: bool = True


class OptimiseRequest(BaseModel):
    waypoints: list[WayPoint] = Field(min_length=2, max_length=25)


@router.get("/config")
def routing_config(_: User = Depends(current_user)):
    has_key = bool(settings.GOOGLE_MAPS_API_KEY.strip())
    return {
        "providers": ["osrm", "straight_line"] + (["google"] if has_key else []),
        "default": "osrm",
        "google_key_configured": has_key,
        "osrm_base_url": settings.OSRM_BASE_URL,
        "avg_speed_kmh": settings.ROUTE_AVG_SPEED_KMH,
    }


@router.post("/route")
def route(body: RouteRequest, _: User = Depends(current_user)):
    """Real road route through the waypoints in order, plus alternative ways."""
    wps = [w.model_dump() for w in body.waypoints]
    return routing_svc.road_route(wps, alternatives=body.alternatives)


@router.post("/optimise")
def optimise(body: OptimiseRequest, _: User = Depends(current_user)):
    """Shortest visiting order over real roads (TSP), start fixed at the first stop."""
    wps = [w.model_dump() for w in body.waypoints]
    return routing_svc.optimise_order(wps)
