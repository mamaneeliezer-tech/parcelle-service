from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # Geocoding API (BAN - Base Adresse Nationale)
    GEOCODE_URL: str = "https://api-adresse.data.gouv.fr/search/"
    GEOCODE_TIMEOUT: float = 10.0
    GEOCODE_MIN_SCORE: float = 0.4
    GEOCODE_MAX_RESULTS: int = 5

    # IGN Géoplateforme WFS — Parcellaire Express
    WFS_URL: str = "https://data.geopf.fr/wfs/ows"
    WFS_LAYER: str = "BDPARCELLAIRE-VECTEUR_WLD_BDD_WGS84G:parcelle"
    WFS_TIMEOUT: float = 15.0
    # Rayon du BBOX autour du point pour la requête spatiale (degrés, ~100m)
    WFS_BBOX_DELTA: float = 0.001

    # Service
    MAX_ADDRESS_LENGTH: int = 500
    LOG_LEVEL: str = "INFO"

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"


settings = Settings()
