"""Typed domain and dependency exceptions."""


class DomainError(Exception):
    """Base exception for domain-level failures."""


class ProductNotFoundError(DomainError):
    """Raised when one or more requested product IDs do not exist upstream."""

    def __init__(self, missing_product_ids: tuple[str, ...]) -> None:
        self.missing_product_ids = tuple(sorted(missing_product_ids))
        ids_str = ", ".join(self.missing_product_ids)
        super().__init__(f"Unknown product IDs: {ids_str}")


class DependencyError(DomainError):
    """Base exception for external Product Capability API failures."""


class DependencyTimeoutError(DependencyError):
    """Raised when the Product Capability API exceeds its timeout."""


class DependencyTechnicalError(DependencyError):
    """Raised when the Product Capability API returns a technical/5xx error."""


class DependencyInvalidResponseError(DependencyError):
    """Raised when the Product Capability API returns malformed or invalid data."""
