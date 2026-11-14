"""Safe framing failures, without reflecting untrusted wire data."""

from ebinex_sdk.exceptions import TransportError


class ProtocolDecodeError(TransportError):
    """Malformed, truncated or oversized protocol data."""
