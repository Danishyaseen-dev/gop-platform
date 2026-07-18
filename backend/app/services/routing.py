"""
Route providers — real road routing.

Providers behind ONE interface, chosen by config (no code change to swap):

  * OsrmProvider (default)   — real roads, real driving distance/duration,
    alternative routes, and true shortest-stop-order via OSRM's /trip (TSP).
    Keyless. Default base URL is the public OSRM demo server, which is rate
    limited and NOT for production — point OSRM_BASE_URL at your own OSRM
    instance for production use.
  * GoogleProvider           — stub; enabled only when GOOGLE_MAPS_API_KEY is
    set. Left unimplemented on purpose rather than faked.
  * straight-line fallback   — used automatically when no routing engine is
    reachable (offline dev), so the app never breaks. Clearly labelled.

Everything returns the same normalised shape so the frontend never branches on
provider.
"""
from __future__ import annotations

import logging
import math

import httpx

from ..config import settings

log = logging.getLogger("gop")

# keep the UI responsive: fail over to straight-line rather than hang
OSRM_TIMEOUT = 10.0


def haversine_km(a: dict, b: dict) -> float:
    R = 6371.0
    dlat = math.radians(b["lat"] - a["lat"])
    dlon = math.radians(b["lon"] - a["lon"])
    h = (math.sin(dlat / 2) ** 2
         + math.cos(math.radians(a["lat"])) * math.cos(math.radians(b["lat"])) * math.sin(dlon / 2) ** 2)
    return 2 * R * math.asin(math.sqrt(h))


def _coords(waypoints: list[dict]) -> str:
    return ";".join(f"{w['lon']:.6f},{w['lat']:.6f}" for w in waypoints)


def _straight_line_route(waypoints: list[dict], note: str) -> dict:
    """Fallback: geometry is the waypoints themselves; distance is haversine."""
    total_km = sum(haversine_km(waypoints[i], waypoints[i + 1]) for i in range(len(waypoints) - 1))
    speed = settings.ROUTE_AVG_SPEED_KMH or 50.0
    legs = [
        {
            "distance_m": haversine_km(waypoints[i], waypoints[i + 1]) * 1000,
            "duration_s": haversine_km(waypoints[i], waypoints[i + 1]) / speed * 3600,
        }
        for i in range(len(waypoints) - 1)
    ]
    return {
        "provider": "straight_line",
        "is_road_route": False,
        "note": note,
        "routes": [{
            "distance_m": total_km * 1000,
            "duration_s": total_km / speed * 3600,
            "geometry": [[w["lat"], w["lon"]] for w in waypoints],
            "legs": legs,
        }],
    }


def _normalise_osrm(data: dict) -> list[dict]:
    out = []
    for r in data.get("routes", []):
        # OSRM geojson coords are [lon, lat]; Leaflet wants [lat, lon]
        geom = [[c[1], c[0]] for c in r.get("geometry", {}).get("coordinates", [])]
        out.append({
            "distance_m": r.get("distance", 0.0),
            "duration_s": r.get("duration", 0.0),
            "geometry": geom,
            "legs": [{"distance_m": l.get("distance", 0.0), "duration_s": l.get("duration", 0.0)}
                     for l in r.get("legs", [])],
        })
    return out


def road_route(waypoints: list[dict], alternatives: bool = True) -> dict:
    """
    Real road route through waypoints IN THE GIVEN ORDER.
    Returns the shortest/fastest route first, plus alternative ways when OSRM
    offers them. Falls back to straight-line if the engine is unreachable.
    """
    if len(waypoints) < 2:
        return {"provider": "none", "is_road_route": False, "note": "Need at least 2 stops.", "routes": []}

    if settings.GOOGLE_MAPS_API_KEY.strip():
        # A real Google Directions implementation would go here (server-side so
        # the key is never exposed). Not faked — fall through to OSRM for now.
        log.info("GOOGLE_MAPS_API_KEY set, but the Google provider is not implemented; using OSRM.")

    base = settings.OSRM_BASE_URL.rstrip("/")
    url = f"{base}/route/v1/driving/{_coords(waypoints)}"
    params = {
        # "simplified" still follows the real road shape but is far lighter than
        # "full" (thousands fewer points => seconds faster, same look on screen).
        "overview": "simplified",
        "geometries": "geojson",
        # OSRM takes a COUNT here. Alternatives only exist for 2-stop routes and
        # only when genuinely distinct ways exist — same as Google.
        "alternatives": "3" if alternatives else "false",
        "steps": "false",
    }
    try:
        r = httpx.get(url, params=params, timeout=OSRM_TIMEOUT)
        r.raise_for_status()
        data = r.json()
        if data.get("code") != "Ok" or not data.get("routes"):
            raise ValueError(data.get("message") or data.get("code") or "no route")
        return {
            "provider": "osrm",
            "is_road_route": True,
            "note": "Real road route (OSRM).",
            "routes": _normalise_osrm(data),
        }
    except Exception as exc:
        log.warning("OSRM route failed (%s) — falling back to straight-line", exc)
        return _straight_line_route(
            waypoints,
            "Routing engine unreachable — showing straight-line distance (not road distance).",
        )


def optimise_order(waypoints: list[dict]) -> dict:
    """
    Shortest visiting order over REAL roads via OSRM /trip (solves the TSP),
    keeping the first stop as the start and not returning to it.
    Falls back to a haversine nearest-neighbour + 2-opt heuristic when offline.
    """
    n = len(waypoints)
    if n < 3:
        return {"order": list(range(n)), "provider": "none", "is_road_route": False}

    base = settings.OSRM_BASE_URL.rstrip("/")
    url = f"{base}/trip/v1/driving/{_coords(waypoints)}"
    params = {"source": "first", "roundtrip": "false", "overview": "false"}
    try:
        r = httpx.get(url, params=params, timeout=OSRM_TIMEOUT)
        r.raise_for_status()
        data = r.json()
        if data.get("code") != "Ok":
            raise ValueError(data.get("message") or data.get("code"))
        # waypoints[i].waypoint_index = position of input i in the optimised trip
        order = [None] * n
        for i, w in enumerate(data.get("waypoints", [])):
            order[w["waypoint_index"]] = i
        if any(o is None for o in order):
            raise ValueError("incomplete trip ordering")
        return {"order": order, "provider": "osrm", "is_road_route": True}
    except Exception as exc:
        log.warning("OSRM trip failed (%s) — falling back to haversine heuristic", exc)
        return {"order": _nn_2opt(waypoints), "provider": "straight_line", "is_road_route": False}


# ---- offline heuristic fallback (indices) ----
def _path_km(idx: list[int], wps: list[dict]) -> float:
    return sum(haversine_km(wps[idx[i]], wps[idx[i + 1]]) for i in range(len(idx) - 1))


def _nn_2opt(wps: list[dict]) -> list[int]:
    remaining = list(range(1, len(wps)))
    order = [0]
    while remaining:
        last = order[-1]
        nxt = min(remaining, key=lambda i: haversine_km(wps[last], wps[i]))
        remaining.remove(nxt)
        order.append(nxt)

    improved = True
    while improved:
        improved = False
        for i in range(1, len(order) - 1):
            for k in range(i + 1, len(order)):
                cand = order[:i] + order[i:k + 1][::-1] + order[k + 1:]
                if _path_km(cand, wps) + 1e-9 < _path_km(order, wps):
                    order, improved = cand, True
    return order
