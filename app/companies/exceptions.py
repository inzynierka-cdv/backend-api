class CompanyLookupError(Exception):
    """Bazowy wyjatek modulu companies."""


class InvalidIdentifier(CompanyLookupError):
    """Podany NIP/REGON ma zly format lub zla suma kontrolna."""


class CompanyNotFound(CompanyLookupError):
    """Rejestr nie zwrocil zadnego podmiotu dla podanego identyfikatora."""


class RegistryUnavailable(CompanyLookupError):
    """Zewnetrzny rejestr jest niedostepny, zwrocil blad albo skonczyl sie limit."""

    def __init__(self, registry: str, detail: str = "") -> None:
        message = f"{registry} unavailable"
        if detail:
            message = f"{message}: {detail}"
        super().__init__(message)
        self.registry = registry
