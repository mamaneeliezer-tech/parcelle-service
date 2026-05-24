import logging
import time
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import settings
from app.exceptions import (
    AddressNotFoundError,
    AmbiguousAddressError,
    NoParcellesFoundError,
    UpstreamAPIError,
    UpstreamTimeoutError,
)
from app.models import (
    AmbiguousAddressResponse,
    Coordinates,
    ErrorResponse,
    ParcelleRequest,
    ParcelleResponse,
)
from app.services import cadastre, geocoder

logging.basicConfig(
    level=settings.LOG_LEVEL,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S",
)
logger = logging.getLogger(__name__)

# ── Cycle de vie ──────────────────────────────────────────────────────────────

http_client: httpx.AsyncClient | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global http_client
    http_client = httpx.AsyncClient(
        headers={"User-Agent": "parcelle-service/1.0"},
        follow_redirects=True,
    )
    logger.info("Service démarré")
    yield
    await http_client.aclose()
    logger.info("Service arrêté")


# ── Application ───────────────────────────────────────────────────────────────

app = FastAPI(
    title="Service Parcelles Cadastrales",
    description=(
        "Extrait les parcelles cadastrales françaises à partir d'une **adresse** "
        "ou de coordonnées **lat/lon** (WGS84).\n\n"
        "Sources : BAN (api-adresse.data.gouv.fr) + WFS IGN Géoplateforme."
    ),
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


@app.middleware("http")
async def add_process_time_header(request: Request, call_next):
    start = time.perf_counter()
    response: Response = await call_next(request)
    response.headers["X-Process-Time-Ms"] = f"{(time.perf_counter() - start) * 1000:.1f}"
    return response


# ── Helpers ───────────────────────────────────────────────────────────────────

def _require_client() -> httpx.AsyncClient:
    if http_client is None:
        raise RuntimeError("Client HTTP non initialisé")
    return http_client


async def _resolve_from_address(address: str) -> ParcelleResponse:
    client = _require_client()
    geocoded = await geocoder.geocode(client, address)
    parcelles = await cadastre.get_parcelles(client, geocoded.coordinates)
    return ParcelleResponse(
        source="address",
        address=geocoded,
        parcelles=parcelles,
        count=len(parcelles),
    )


async def _resolve_from_coords(lat: float, lon: float) -> ParcelleResponse:
    client = _require_client()
    coords = Coordinates(lon=lon, lat=lat)
    parcelles = await cadastre.get_parcelles(client, coords)
    return ParcelleResponse(
        source="coordinates",
        coordinates=coords,
        parcelles=parcelles,
        count=len(parcelles),
    )


async def _handle_errors(coro) -> ParcelleResponse | JSONResponse:
    try:
        return await coro
    except AmbiguousAddressError as exc:
        body = AmbiguousAddressResponse(
            error="Adresse ambiguë. Précisez parmi les candidats ci-dessous.",
            input=exc.args[0],
            candidates=exc.candidates,
        )
        return JSONResponse(status_code=300, content=body.model_dump())
    except AddressNotFoundError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except NoParcellesFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except UpstreamTimeoutError as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Service externe '{exc.service}' ne répond pas. Réessayez dans quelques instants.",
        )
    except UpstreamAPIError as exc:
        logger.error("Erreur upstream : %s", exc)
        raise HTTPException(
            status_code=503,
            detail=f"Service externe '{exc.service}' a retourné une erreur.",
        )
    except Exception as exc:
        logger.exception("Erreur inattendue : %s", exc)
        raise HTTPException(status_code=500, detail="Erreur interne du serveur.")


# ── Routes ────────────────────────────────────────────────────────────────────

@app.get("/health", tags=["Système"])
async def health():
    return {"status": "ok"}


@app.post(
    "/parcelles",
    response_model=ParcelleResponse,
    responses={
        300: {"model": AmbiguousAddressResponse, "description": "Adresse ambiguë"},
        400: {"model": ErrorResponse, "description": "Adresse invalide ou introuvable"},
        404: {"model": ErrorResponse, "description": "Aucune parcelle trouvée"},
        503: {"model": ErrorResponse, "description": "API externe indisponible"},
    },
    tags=["Parcelles"],
)
async def get_parcelles_post(body: ParcelleRequest):
    """
    Retourne les parcelles cadastrales.

    **Option 1 — adresse textuelle :**
    ```json
    { "address": "36 rue du clos des noyers 94700 Maisons-Alfort" }
    ```

    **Option 2 — coordonnées GPS (WGS84) :**
    ```json
    { "lat": 48.793946, "lon": 2.437369 }
    ```
    """
    if body.address:
        return await _handle_errors(_resolve_from_address(body.address))
    return await _handle_errors(_resolve_from_coords(body.lat, body.lon))


@app.get(
    "/parcelles",
    response_model=ParcelleResponse,
    responses={
        300: {"model": AmbiguousAddressResponse, "description": "Adresse ambiguë"},
        400: {"model": ErrorResponse, "description": "Adresse invalide ou introuvable"},
        404: {"model": ErrorResponse, "description": "Aucune parcelle trouvée"},
        503: {"model": ErrorResponse, "description": "API externe indisponible"},
    },
    tags=["Parcelles"],
)
async def get_parcelles_get(
    address: str | None = Query(
        default=None,
        min_length=3,
        max_length=500,
        description="Adresse postale française",
        examples=["36 rue du clos des noyers 94700 Maisons-Alfort"],
    ),
    lat: float | None = Query(default=None, ge=-90.0, le=90.0, description="Latitude WGS84"),
    lon: float | None = Query(default=None, ge=-180.0, le=180.0, description="Longitude WGS84"),
):
    """
    Retourne les parcelles cadastrales (version GET).

    - Via adresse : `?address=36 rue du clos des noyers 94700 Maisons-Alfort`
    - Via coordonnées : `?lat=48.793946&lon=2.437369`
    """
    has_address = address is not None
    has_coords = lat is not None and lon is not None
    has_partial = (lat is None) != (lon is None)

    if has_partial:
        raise HTTPException(status_code=422, detail="lat et lon doivent être fournis ensemble")
    if not has_address and not has_coords:
        raise HTTPException(status_code=422, detail="Fournissez 'address' ou 'lat'+'lon'")
    if has_address and has_coords:
        raise HTTPException(status_code=422, detail="Fournissez 'address' OU 'lat'+'lon', pas les deux")

    if address:
        address = " ".join(address.split())
        return await _handle_errors(_resolve_from_address(address))
    return await _handle_errors(_resolve_from_coords(lat, lon))
