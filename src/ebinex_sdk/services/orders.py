from ebinex_sdk.exceptions import FeatureNotImplementedError
from ebinex_sdk.models import Order, OrderRequest
from ebinex_sdk.services._base import Service


class OrderService(Service):
    async def place(self, request: OrderRequest) -> Order:
        raise FeatureNotImplementedError("orders.place")

    async def get(self, order_id: str) -> Order:
        raise FeatureNotImplementedError("orders.get")

    async def wait_result(self, order_id: str) -> Order:
        raise FeatureNotImplementedError("orders.wait_result")

    async def history(self, *, limit: int = 100) -> tuple[Order, ...]:
        raise FeatureNotImplementedError("orders.history")
