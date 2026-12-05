"""Exact integer intermediates and checked signed-int64 state writes."""
from __future__ import annotations

import numpy as np

I64_MAX = (1 << 63) - 1
I64_MIN = -(1 << 63)


def integer(value, *, label: str = "value") -> int:
    if isinstance(value, (bool, np.bool_)) or not isinstance(value, (int, np.integer)):
        raise ValueError(f"{label} must be an integer")
    return int(value)


def checked_i64(value, *, label: str = "value", nonnegative: bool = False) -> int:
    value = integer(value, label=label)
    if value < (0 if nonnegative else I64_MIN) or value > I64_MAX:
        raise OverflowError(f"{label} outside representable signed-int64 domain")
    return value


def exact_sum(values) -> int:
    """No NumPy fixed-width accumulator: result is an unbounded Python int."""
    a = np.asarray(values)
    if not a.size:
        return 0
    if a.dtype.kind == "b":
        return int(np.count_nonzero(a))
    if a.dtype.kind in "iu":
        low, high = int(a.min()), int(a.max())
        # Prove every possible partial sum fits, not merely the final sum.
        if max(abs(low), abs(high)) * a.size <= I64_MAX:
            return int(a.sum(dtype=np.int64))
    return sum(integer(value) for value in a.flat)


def exact_dot(left, right) -> int:
    a, b = np.asarray(left), np.asarray(right)
    if a.shape != b.shape:
        raise ValueError("dot operands must have equal shapes")
    return sum(int(x) * int(y) for x, y in zip(a.flat, b.flat, strict=True))


def add_at(array: np.ndarray, index: int, amount: int) -> None:
    """Checked increment of one nonnegative integer stock or flow."""
    array[index] = checked_i64(int(array[index]) + integer(amount),
                               nonnegative=True, label="stock/flow increment")


def add_nonnegative(array: np.ndarray, increment: np.ndarray) -> None:
    if array.shape != increment.shape:
        raise ValueError("stock increment shape differs")
    if np.any(array < 0) or np.any(increment < 0):
        raise ValueError("stock increment requires nonnegative inputs")
    if np.any(increment > I64_MAX - array):
        raise OverflowError("stock increment exceeds signed int64")
    array += increment


def floor_stock_fraction(stock: np.ndarray, rate: float) -> np.ndarray:
    """Retain historical float floor for normal stocks; handle endpoint exactly.

    For stocks beyond exact float integer representation, use rational
    decimal-rate arithmetic, which cannot produce an out-of-stock loss.
    """
    from fractions import Fraction
    if rate == 0:
        return np.zeros_like(stock)
    if rate == 1:
        return stock.copy()
    if not 0 <= rate <= 1:
        raise ValueError("fraction outside [0,1]")
    if not np.any(stock > (1 << 53) - 1):
        return np.floor(stock.astype(np.float64) * rate).astype(np.int64)
    fraction = Fraction(str(rate))
    return np.array([int(value) * fraction.numerator // fraction.denominator
                     for value in stock], dtype=np.int64)


def floor_fraction(value: int, rate: float) -> int:
    """Historical rounding at ordinary scales; exact decimal rates at large scales."""
    import math
    from fractions import Fraction
    value = integer(value)
    if value < 0 or not 0 <= rate <= 1:
        raise ValueError("nonnegative value and rate in [0,1] required")
    if rate == 0:
        return 0
    if rate == 1:
        return value
    if value <= (1 << 53) - 1:
        return math.floor(value * rate)
    q = Fraction(str(rate))
    return value * q.numerator // q.denominator
