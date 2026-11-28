from enum import StrEnum


class Environment(StrEnum):
    TEST = "TEST"
    REAL = "REAL"


class Direction(StrEnum):
    """Direções do SDK; o mapeamento para o protocolo ainda será implementado."""

    CALL = "CALL"
    PUT = "PUT"
