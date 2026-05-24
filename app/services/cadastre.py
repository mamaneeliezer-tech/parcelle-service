import logging

import httpx
from shapely.geometry import Point, shape

from app.config import settings
from app.exceptions import (
    NoParcellesFoundError,
    UpstreamAPIError,
    UpstreamTimeoutError,
)
from app.models import Coordinates, Parcelle

logger = logging.getLogger(__name__)

SERVICE_NAME = "data.geopf.fr (WFS cadastre)"


def _build_idu(props: dict) -> str:
    """
    Construit l'Identifiant Unique de parcelle (IDU).
    Format IGN : code_dep(2) + code_com(3) + com_abs(3) + section(2) + numero(4)
    Exemple : 94046000BE0081
    """
    return (
        props.get("code_dep", "")
        + props.get("code_com", "")
        + props.get("com_abs", "000")
        + props.get("section", "")
        + props.get("numero", "")
    )


def _parse_feature(feature: dict) -> Parcelle:
    props = feature.get("properties", {})
    geometry = feature.get("geometry")
    code_dep = props.get("code_dep", "")
    code_com = props.get("code_com", "")

    return Parcelle(
        id=_build_idu(props),
        numero=props.get("numero", ""),
        section=props.get("section", ""),
        feuille=props.get("feuille"),
        code_commune=code_dep + code_com,
        nom_commune=props.get("nom_com"),
        code_departement=code_dep or None,
        geometry=geometry,
    )


def _filter_containing(features: list[dict], point: Coordinates) -> list[dict]:
    """
    Filtre les features WFS pour ne garder que celles dont le polygone
    contient réellement le point (évite les faux positifs du BBOX).
    Si aucune ne contient le point exactement, retourne toutes les candidates
    triées par distance au centroïde (cas limite : point sur une limite).
    """
    pt = Point(point.lon, point.lat)
    exact: list[dict] = []
    candidates_with_dist: list[tuple[float, dict]] = []

    for feature in features:
        geom_raw = feature.get("geometry")
        if not geom_raw:
            continue
        try:
            geom = shape(geom_raw)
            if geom.contains(pt):
                exact.append(feature)
            else:
                dist = geom.distance(pt)
                candidates_with_dist.append((dist, feature))
        except Exception as e:
            logger.debug("Géométrie invalide ignorée : %s", e)

    if exact:
        return exact

    # Point sur une frontière ou géocodage légèrement décalé :
    # on retourne la parcelle la plus proche (dans le rayon du BBOX)
    if candidates_with_dist:
        candidates_with_dist.sort(key=lambda x: x[0])
        logger.info(
            "Point hors polygone exact, parcelle la plus proche retournée "
            "(distance=%.6f°)", candidates_with_dist[0][0]
        )
        return [candidates_with_dist[0][1]]

    return []


async def get_parcelles(client: httpx.AsyncClient, coordinates: Coordinates) -> list[Parcelle]:
    """
    Récupère les parcelles cadastrales au voisinage d'un point GPS
    via le WFS de la Géoplateforme IGN.

    Stratégie :
      1. BBOX query ±WFS_BBOX_DELTA degrés autour du point
      2. Filtre point-in-polygon pour ne garder que la parcelle réelle

    Lève :
        NoParcellesFoundError  – aucune parcelle dans le BBOX ou après filtre
        UpstreamAPIError       – erreur HTTP
        UpstreamTimeoutError   – délai dépassé
    """
    delta = settings.WFS_BBOX_DELTA
    bbox = (
        f"{coordinates.lon - delta},{coordinates.lat - delta},"
        f"{coordinates.lon + delta},{coordinates.lat + delta},"
        "EPSG:4326"
    )

    params = {
        "SERVICE": "WFS",
        "REQUEST": "GetFeature",
        "VERSION": "2.0.0",
        "TYPENAMES": settings.WFS_LAYER,
        "outputFormat": "application/json",
        "BBOX": bbox,
        "count": 50,  # suffisant pour un BBOX de ~200m×200m
    }

    logger.info(
        "Requête WFS cadastre — lon=%.6f lat=%.6f BBOX_delta=%.4f°",
        coordinates.lon,
        coordinates.lat,
        delta,
    )

    try:
        resp = await client.get(
            settings.WFS_URL,
            params=params,
            timeout=settings.WFS_TIMEOUT,
        )
    except httpx.TimeoutException:
        logger.warning("Timeout WFS cadastre")
        raise UpstreamTimeoutError(SERVICE_NAME)
    except httpx.RequestError as exc:
        logger.error("Erreur réseau WFS : %s", exc)
        raise UpstreamAPIError(SERVICE_NAME, detail=str(exc))

    if resp.status_code != 200:
        logger.error("WFS HTTP %d : %s", resp.status_code, resp.text[:300])
        raise UpstreamAPIError(SERVICE_NAME, status_code=resp.status_code)

    data = resp.json()
    features = data.get("features", [])

    if not features:
        raise NoParcellesFoundError(
            f"Aucune parcelle cadastrale trouvée aux coordonnées "
            f"({coordinates.lat:.6f}, {coordinates.lon:.6f}). "
            "La zone est peut-être non cadastrée (voirie, domaine public maritime…)"
        )

    logger.info("%d parcelle(s) dans le BBOX, filtre point-in-polygon…", len(features))

    matched = _filter_containing(features, coordinates)

    if not matched:
        raise NoParcellesFoundError(
            f"Parcelles trouvées dans la zone mais aucune ne contient exactement "
            f"le point ({coordinates.lat:.6f}, {coordinates.lon:.6f}). "
            "Essayez des coordonnées plus précises ou une adresse plus complète."
        )

    parcelles = [_parse_feature(f) for f in matched]
    logger.info("%d parcelle(s) retournée(s) après filtre", len(parcelles))
    return parcelles
