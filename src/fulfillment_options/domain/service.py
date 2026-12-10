"""Domain service evaluating fulfillment method eligibility."""

from fulfillment_options.domain.models import FulfillmentEvaluation, FulfillmentRequest
from fulfillment_options.domain.ports import ProductCapabilityClient


class FulfillmentService:
    """Evaluates STANDARD, EXPRESS, and LOCKER eligibility for a shopping cart."""

    def __init__(self, capability_client: ProductCapabilityClient) -> None:
        self._capability_client = capability_client

    async def evaluate(self, request: FulfillmentRequest) -> FulfillmentEvaluation:
        """Evaluate available and unavailable fulfillment methods for the given cart."""
        raise NotImplementedError
