from typing import Any
from pydantic import BaseModel, Field, field_validator, model_validator


# ── Requête ──────────────────────────────────────────────────────────────────

class ParcelleRequest(BaseModel):
    """
    Accepte soit une adresse textuelle, soit des coordonnées GPS (WGS84).
    L'un ou l'autre est obligatoire, pas les deux à la fois.
    """
    address: str | None = Field(
        default=None,
        min_length=3,
        max_length=500,
        examples=["36 rue du clos des noyers 94700 Maisons-Alfort"],
    )
    lat: float | None = Field(default=None, ge=-90.0, le=90.0, examples=[48.793946])
    lon: float | None = Field(default=None, ge=-180.0, le=180.0, examples=[2.437369])

    @field_validator("address")
    @classmethod
    def clean_address(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = " ".join(v.split())
        if not cleaned:
            raise ValueError("L'adresse ne peut pas être vide")
        return cleaned

    @model_validator(mode="after")
    def check_input(self) -> "ParcelleRequest":
        has_address = self.address is not None
        has_coords = self.lat is not None and self.lon is not None
        has_partial_coords = (self.lat is None) != (self.lon is None)

        if has_partial_coords:
            raise ValueError("lat et lon doivent être fournis ensemble")
        if not has_address and not has_coords:
            raise ValueError("Fournissez soit 'address', soit 'lat' + 'lon'")
        if has_address and has_coords:
            raise ValueError("Fournissez 'address' OU 'lat'+'lon', pas les deux")
        return self


# ── Géocodage ─────────────────────────────────────────────────────────────────

class Coordinates(BaseModel):
    lon: float
    lat: float


class GeocodedAddress(BaseModel):
    input: str
    matched: str
    score: float = Field(..., ge=0.0, le=1.0)
    coordinates: Coordinates
    type: str  # housenumber | street | locality | municipality


class GeocodingCandidate(BaseModel):
    label: str
    score: float
    type: str
    coordinates: Coordinates


# ── Parcelles ────────────────────────────────────────────────────────────────

class Parcelle(BaseModel):
    id: str           # IDU IGN : code_dep + code_com + com_abs + section + numero
    numero: str
    section: str
    feuille: int | None = None
    code_commune: str  # code_dep + code_com, ex: "94046"
    nom_commune: str | None = None
    code_departement: str | None = None
    geometry: dict[str, Any] | None = None  # GeoJSON MultiPolygon


# ── Réponses ─────────────────────────────────────────────────────────────────

class ParcelleResponse(BaseModel):
    source: str  # "address" ou "coordinates"
    address: GeocodedAddress | None = None
    coordinates: Coordinates | None = None
    parcelles: list[Parcelle]
    count: int


class AmbiguousAddressResponse(BaseModel):
    error: str
    input: str
    candidates: list[GeocodingCandidate]


class ErrorResponse(BaseModel):
    error: str
    detail: str | None = None
