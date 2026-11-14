"""An accidental external connection must fail before DNS/TCP reaches the broker."""

import socket

import pytest


def test_default_suite_blocks_external_tcp_without_connecting() -> None:
    with socket.socket() as connection:
        with pytest.raises(AssertionError, match="External network"):
            connection.connect(("example.invalid", 443))
