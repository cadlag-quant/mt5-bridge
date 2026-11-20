# Copyright (c) 2026 Cadlag. Licensed under Apache 2.0.
"""Shared helper functions for MT5 bridge tests."""

# MT5 filling mode constants (order type_filling values)
ORDER_FILLING_FOK = 0
ORDER_FILLING_IOC = 1
ORDER_FILLING_RETURN = 2


def resolve_filling_type(filling_mode_bitmask: int) -> int:
    """Convert symbol filling_mode bitmask to order type_filling value.

    MT5 symbol.filling_mode is a bitmask:
      bit 0 (1) = FOK allowed, bit 1 (2) = IOC allowed.
    RETURN is always implicitly allowed when no flags match.
    """
    if filling_mode_bitmask & 1:
        return ORDER_FILLING_FOK
    elif filling_mode_bitmask & 2:
        return ORDER_FILLING_IOC
    else:
        return ORDER_FILLING_RETURN
