"""MCP server exposing the Satellite Tracker's local JSON API as tools.

The Qt app must be running; it serves the API on 127.0.0.1:8765 by default
(override with SAT_TRACKER_API_PORT in both the app and this server's env).
"""

import json
import os
import urllib.error
import urllib.parse
import urllib.request

try:  # mcp >= 2.0
    from mcp.server.mcpserver import MCPServer
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as MCPServer

API_BASE = f"http://127.0.0.1:{os.environ.get('SAT_TRACKER_API_PORT', '8765')}"

mcp = MCPServer("satellite-tracker")


def _request(method: str, path: str, body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        API_BASE + path,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return json.loads(e.read() or b'{"error": "HTTP error"}')
    except urllib.error.URLError as e:
        return {
            "error": f"Satellite Tracker app is not reachable at {API_BASE} ({e.reason}). "
            "Start the SatelliteTracker app first."
        }


@mcp.tool()
def get_status() -> dict:
    """Check that the tracker is running and how many satellites are loaded/visible."""
    return _request("GET", "/health")


@mcp.tool()
def get_observer_location() -> dict:
    """Get the observer location (latitude/longitude in degrees, altitude in meters)."""
    return _request("GET", "/observer")


@mcp.tool()
def set_observer_location(latitude: float, longitude: float, altitude: float = 0.0) -> dict:
    """Set the observer location. Latitude/longitude in degrees, altitude in meters."""
    return _request(
        "POST",
        "/observer",
        {"latitude": latitude, "longitude": longitude, "altitude": altitude},
    )


@mcp.tool()
def get_visible_satellites(with_frequencies_only: bool = False) -> dict:
    """List satellites currently above the observer's horizon.

    Each entry has azimuth/elevation (degrees), range (km), range rate
    (km/s, negative = approaching) and any known radio transponders (MHz).
    Set with_frequencies_only to return only satellites with known transponders.
    """
    result = _request("GET", "/satellites/visible")
    if with_frequencies_only and "satellites" in result:
        result["satellites"] = [s for s in result["satellites"] if s["transponders"]]
        result["count"] = len(result["satellites"])
    return result


@mcp.tool()
def list_all_satellites() -> dict:
    """List every loaded satellite (name, catalog number, visibility, elevation)."""
    result = _request("GET", "/satellites")
    if "satellites" in result:
        result["satellites"] = [
            {
                "name": s["name"],
                "catalogNumber": s["catalogNumber"],
                "isVisible": s["isVisible"],
                "elevation": round(s["position"]["elevation"], 1),
            }
            for s in result["satellites"]
        ]
    return result


@mcp.tool()
def get_satellite(name_or_catalog_number: str) -> dict:
    """Get full details for one satellite by exact name (e.g. "ISS (ZARYA)") or
    NORAD catalog number (e.g. "25544"), including position, transponder
    frequencies, TLE lines and the predicted sky track for the next 20 minutes."""
    return _request("GET", "/satellites/" + urllib.parse.quote(name_or_catalog_number))


@mcp.tool()
def list_catalogs() -> dict:
    """List the satellite catalogs the app can load (id, label, description,
    CelesTrak sources) and which one is loaded now, with its satellite count
    and data age. Catalogs: amateur, russian-weather (Meteor-M 137 MHz LRPT),
    russia-china (all active Russian/Chinese satellites), and constellations
    (starlink, oneweb, kuiper, qianfan, hulianwang, iceye)."""
    return _request("GET", "/catalogs")


@mcp.tool()
def select_catalog(catalog_id: str, refresh: bool = False) -> dict:
    """Load a satellite catalog by id (see list_catalogs). It replaces the
    loaded satellites for every other tool, including get_passes.

    A cached copy younger than 2 hours is used without downloading (CelesTrak
    updates about every 2 hours); otherwise the catalog is downloaded and the
    result has loading=true. Call get_catalog until loading is false before
    querying satellites; if the download failed, get_catalog reports
    lastError and the previous (or stale cached) catalog stays loaded.
    refresh=true re-downloads, still subject to the 2-hour cache.
    """
    return _request("POST", "/catalog", {"id": catalog_id, "refresh": refresh})


@mcp.tool()
def get_catalog() -> dict:
    """Get the loaded catalog: id, label, satellite count, when its data was
    downloaded (dataTimeUtc / dataAgeMinutes), and whether a download is
    still in progress (loading)."""
    return _request("GET", "/catalog")


@mcp.tool()
def refresh_tle_data(url: str | None = None) -> dict:
    """Refresh the loaded catalog's orbital (TLE) data (reuses a cache younger
    than 2 hours). To track a group with no catalog, pass a CelesTrak URL such as
    https://celestrak.org/NORAD/elements/gp.php?GROUP=stations&FORMAT=tle;
    prefer select_catalog for the built-in catalogs."""
    return _request("POST", "/tle/refresh", {"url": url} if url else {})


@mcp.tool()
def get_passes(
    hours: float = 24,
    min_elevation: float = 10,
    satellite: str | None = None,
    receivable_only: bool = False,
) -> dict:
    """Predict upcoming passes over the observer, sorted by rise time.

    Each pass has rise/peak/set times (aosUtc/tcaUtc/losUtc, plus aosLocal),
    maximum elevation (degrees), compass direction, duration and the
    satellite's main receivable downlink. Filter to one satellite by name or
    NORAD number; receivable_only drops satellites the SDR can't tune.
    Higher passes (e.g. above 30 degrees) are much easier to receive.
    """
    params = {"hours": hours, "minElevation": min_elevation}
    if satellite:
        params["satellite"] = satellite
    if receivable_only:
        params["receivableOnly"] = "true"
    return _request("GET", "/passes?" + urllib.parse.urlencode(params))


@mcp.tool()
def get_radio_status() -> dict:
    """Get the SDR radio link status: whether the tracker is connected to the
    rigctl server (Gqrx/SDR++/rigctld), which satellite and transponder it is
    tracking, and the tuned frequency with Doppler shift and manual offset (Hz)."""
    return _request("GET", "/radio")


@mcp.tool()
def connect_radio(host: str | None = None, port: int | None = None) -> dict:
    """Connect to the SDR application's rigctl server. Defaults to the host/port
    set in the app (Gqrx remote control uses 7356, SDR++ and rigctld use 4532)."""
    body: dict = {}
    if host:
        body["host"] = host
    if port:
        body["port"] = port
    return _request("POST", "/radio/connect", body)


@mcp.tool()
def tune_radio(
    name_or_catalog_number: str,
    transponder_index: int | None = None,
    start_at_utc: str | None = None,
) -> dict:
    """Tune the SDR to a satellite downlink and keep it Doppler-corrected.

    transponder_index selects an entry from the satellite's transponder list
    (see get_satellite); by default the first downlink the receiver can tune
    is used. Tracking continues through the pass until stop_radio is called.

    To arm for a future pass instead of tuning now, pass that pass's aosUtc
    (from get_passes) as start_at_utc; tracking then starts 2 minutes before
    the satellite rises.
    """
    body: dict = {"satellite": name_or_catalog_number}
    if transponder_index is not None:
        body["transponder"] = transponder_index
    if start_at_utc:
        body["startAt"] = start_at_utc
    return _request("POST", "/radio/tune", body)


@mcp.tool()
def stop_radio() -> dict:
    """Stop Doppler tracking and cancel any armed pass; the radio stays on its last frequency."""
    return _request("POST", "/radio/stop", {})


if __name__ == "__main__":
    mcp.run()
