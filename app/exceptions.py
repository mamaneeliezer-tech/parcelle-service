class ParcelleServiceError(Exception):
    """Base pour toutes les erreurs métier du service."""


class AddressNotFoundError(ParcelleServiceError):
    """L'adresse n'a pas pu être géocodée."""


class AmbiguousAddressError(ParcelleServiceError):
    """Plusieurs adresses possibles, score de confiance trop faible."""

    def __init__(self, message: str, candidates: list) -> None:
        super().__init__(message)
        self.candidates = candidates


class NoParcellesFoundError(ParcelleServiceError):
    """Aucune parcelle cadastrale trouvée aux coordonnées données."""


class UpstreamAPIError(ParcelleServiceError):
    """Une API externe (géocodage ou cadastre) a renvoyé une erreur."""

    def __init__(self, service: str, status_code: int | None = None, detail: str = "") -> None:
        self.service = service
        self.status_code = status_code
        self.detail = detail
        super().__init__(f"Erreur API {service} (HTTP {status_code}): {detail}")


class UpstreamTimeoutError(ParcelleServiceError):
    """Une API externe a dépassé le délai d'attente."""

    def __init__(self, service: str) -> None:
        self.service = service
        super().__init__(f"Timeout lors de l'appel à {service}")
