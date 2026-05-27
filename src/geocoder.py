from functools import lru_cache
from typing import Optional

try:
    from geopy.geocoders import Nominatim
    from geopy.exc import GeocoderTimedOut, GeocoderServiceError
    _GEOPY_AVAILABLE = True
except ImportError:
    _GEOPY_AVAILABLE = False

try:
    import reverse_geocoder as _rg
    _OFFLINE_AVAILABLE = True
except ImportError:
    _OFFLINE_AVAILABLE = False

_geolocator = None

# Granularity options: "country", "city" (default), "neighborhood"
GRANULARITY_COUNTRY      = "country"
GRANULARITY_CITY         = "city"
GRANULARITY_NEIGHBORHOOD = "neighborhood"


def _get_geolocator():
    global _geolocator
    if _geolocator is None and _GEOPY_AVAILABLE:
        _geolocator = Nominatim(user_agent="photo_organizer_app", timeout=5)
    return _geolocator


@lru_cache(maxsize=512)
def _reverse_geocode_online(lat: float, lon: float) -> tuple[Optional[str], Optional[str], Optional[str]]:
    """Returns (neighborhood, city, country) via Nominatim. Any may be None."""
    geo = _get_geolocator()
    if geo is None:
        return None, None, None
    try:
        location = geo.reverse((lat, lon), language="en", exactly_one=True)
        if not location:
            return None, None, None
        addr = location.raw.get("address", {})
        neighborhood = (
            addr.get("suburb")
            or addr.get("neighbourhood")
            or addr.get("quarter")
        )
        city = (
            addr.get("city")
            or addr.get("town")
            or addr.get("village")
            or addr.get("county")
            or addr.get("state")
        )
        country = addr.get("country")
        return neighborhood, city, country
    except (GeocoderTimedOut, GeocoderServiceError, Exception):
        return None, None, None


@lru_cache(maxsize=512)
def _reverse_geocode_offline(lat: float, lon: float) -> tuple[Optional[str], Optional[str]]:
    """Returns (city, country) using bundled offline database."""
    if not _OFFLINE_AVAILABLE:
        return None, None
    try:
        results = _rg.search([(lat, lon)], verbose=False)
        if results:
            r = results[0]
            return r.get("name"), r.get("cc")
        return None, None
    except Exception:
        return None, None


def reverse_geocode(lat: float, lon: float) -> tuple[Optional[str], Optional[str]]:
    """Returns (city_or_region, country). Falls back to offline DB on failure."""
    _, city, country = _reverse_geocode_online(lat, lon)
    if city or country:
        return city, country
    # Offline fallback
    city_off, cc = _reverse_geocode_offline(lat, lon)
    return city_off, cc


def location_label(
    lat: Optional[float],
    lon: Optional[float],
    granularity: str = GRANULARITY_CITY,
) -> Optional[str]:
    """Returns a human-readable location string at the requested granularity."""
    if lat is None or lon is None:
        return None

    rlat, rlon = round(lat, 4), round(lon, 4)

    if granularity == GRANULARITY_COUNTRY:
        _, city, country = _reverse_geocode_online(rlat, rlon)
        if not country:
            _, cc = _reverse_geocode_offline(rlat, rlon)
            country = cc
        return country or None

    if granularity == GRANULARITY_NEIGHBORHOOD:
        neighborhood, city, country = _reverse_geocode_online(rlat, rlon)
        if not city and not country:
            city, cc = _reverse_geocode_offline(rlat, rlon)
            country = cc
        parts = [p for p in [neighborhood, city, country] if p]
        return ", ".join(parts) if parts else None

    # Default: GRANULARITY_CITY
    city, country = reverse_geocode(rlat, rlon)
    if city and country:
        return f"{city}, {country}"
    return country or city or None
