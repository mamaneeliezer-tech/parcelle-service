import logging

import httpx

from app.config import settings
from app.exceptions import (
    AddressNotFoundError,
    AmbiguousAddressError,
    UpstreamAPIError,
    UpstreamTimeoutError,
)
from app.models import Coordinates, GeocodingCandidate, GeocodedAddress

logger = logging.getLogger(__name__)

SERVICE_NAME = "api-adresse.data.gouv.fr"


def _parse_feature(feature: dict) -> GeocodingCandidate:
    props = feature["properties"]
    lon, lat = feature["geometry"]["coordinates"]
    return GeocodingCandidate(
        label=props.get("label", ""),
        score=props.get("score", 0.0),
        type=props.get("type", "unknown"),
        coordinates=Coordinates(lon=lon, lat=lat),
    )


async def geocode(client: httpx.AsyncClient, address: str) -> GeocodedAddress:
    """
    Géocode une adresse française via l'API BAN (Base Adresse Nationale).

    Lève :
        AddressNotFoundError     – aucun résultat retourné
        AmbiguousAddressError    – le meilleur résultat est sous le seuil de confiance
        UpstreamAPIError         – erreur HTTP côté API
        UpstreamTimeoutError     – délai d'attente dépassé
    """
    params = {
        "q": address,
        "limit": settings.GEOCODE_MAX_RESULTS,
        "autocomplete": 0,
    }

    logger.info("Géocodage de l'adresse : %r", address)

    try:
        resp = await client.get(
            settings.GEOCODE_URL,
            params=params,
            timeout=settings.GEOCODE_TIMEOUT,
        )
    except httpx.TimeoutException:
        logger.warning("Timeout lors du géocodage de %r", address)
        raise UpstreamTimeoutError(SERVICE_NAME)
    except httpx.RequestError as exc:
        logger.error("Erreur réseau géocodage : %s", exc)
        raise UpstreamAPIError(SERVICE_NAME, detail=str(exc))

    if resp.status_code != 200:
        logger.error("API géocodage HTTP %d pour %r", resp.status_code, address)
        raise UpstreamAPIError(SERVICE_NAME, status_code=resp.status_code)

    data = resp.json()
    features = data.get("features", [])

    if not features:
        logger.info("Aucun résultat de géocodage pour %r", address)
        raise AddressNotFoundError(f"Adresse introuvable : {address!r}")

    candidates = [_parse_feature(f) for f in features]
    best = candidates[0]

    logger.info(
        "Meilleur résultat : %r (score=%.2f, type=%s)",
        best.label,
        best.score,
        best.type,
    )

    if best.score < settings.GEOCODE_MIN_SCORE:
        logger.info(
            "Score de confiance trop faible (%.2f < %.2f) pour %r",
            best.score,
            settings.GEOCODE_MIN_SCORE,
            address,
        )
        raise AmbiguousAddressError(
            f"Adresse ambiguë (confiance {best.score:.0%}). "
            "Précisez l'adresse parmi les candidats.",
            candidates=candidates,
        )

    return GeocodedAddress(
        input=address,
        matched=best.label,
        score=best.score,
        coordinates=best.coordinates,
        type=best.type,
    )
