"""Representation of range types: a numerical base type limited to a range of its values

A range type (e.g. `U8 in [0, 10)`) serializes exactly as its base type, but only the values between its bounds are
valid. Each constructed range type is a subclass of both RangeType and its base type, and thus may be used wherever
the base type is used.
"""

import math
import struct

from .numerical_types import F32Type, FloatType, IntegerType
from .type_base import DictionaryType
from .type_exceptions import TypeMismatchException, TypeRangeException


class RangeType(DictionaryType):
    """Numerical type limited to a range of the values of its base type

    Class properties set on each constructed sub-type:
        BASE_TYPE: numerical type (e.g. U8Type) used to serialize the value
        LOWER_BOUND: (value, inclusive) tuple or None when there is no lower bound
        UPPER_BOUND: (value, inclusive) tuple or None when there is no upper bound
    """

    BASE_TYPE = None
    LOWER_BOUND = None
    UPPER_BOUND = None

    _BASES = {}

    @classmethod
    def construct_type(cls, name, base_type, lower_bound=None, upper_bound=None):
        """Constructs a range sub-type

        Args:
            name: name of the range type (e.g. "U8 in [0, 10)")
            base_type: integer or floating point type to limit
            lower_bound: (value, inclusive) pair or None for no lower bound
            upper_bound: (value, inclusive) pair or None for no upper bound
        """
        if (
            not isinstance(base_type, type)
            or not issubclass(base_type, (IntegerType, FloatType))
            or issubclass(base_type, RangeType)
        ):
            raise TypeMismatchException((IntegerType, FloatType), base_type)
        lower_bound = cls._check_bound(base_type, lower_bound)
        upper_bound = cls._check_bound(base_type, upper_bound)
        if lower_bound is not None and upper_bound is not None:
            low, high = cls._comparable(base_type, lower_bound[0]), cls._comparable(base_type, upper_bound[0])
            if issubclass(base_type, IntegerType):
                # Integer bounds compare as the inclusive values they admit: (3, 4) holds no integer
                low, high = low + (not lower_bound[1]), high - (not upper_bound[1])
                empty = low > high
            else:
                empty = low > high or (low == high and not (lower_bound[1] and upper_bound[1]))
            if empty:
                raise TypeRangeException(lower_bound[0], f"range {name} contains no values")
        # Parent mixing the range behavior into the base type, shared by every range of that base type
        parent = cls._BASES.setdefault(
            base_type, type(f"Range{base_type.__name__}", (cls, base_type), {})
        )
        return DictionaryType.construct_type(
            parent,
            name,
            BASE_TYPE=base_type,
            LOWER_BOUND=lower_bound,
            UPPER_BOUND=upper_bound,
        )

    @staticmethod
    def _check_bound(base_type, bound):
        """Check a bound and normalize it to a (value, inclusive) tuple or None"""
        if bound is None:
            return None
        if not isinstance(bound, (tuple, list)) or len(bound) != 2:
            raise TypeMismatchException(tuple, type(bound))
        value, inclusive = bound
        # JSON writers may emit an integer bound as a float (10.0)
        if issubclass(base_type, IntegerType) and isinstance(value, float) and value.is_integer():
            value = int(value)
        if not isinstance(inclusive, bool):
            raise TypeMismatchException(bool, type(inclusive))
        expected = int if issubclass(base_type, IntegerType) else (int, float)
        if isinstance(value, bool) or not isinstance(value, expected):
            raise TypeMismatchException(expected, type(value))
        if isinstance(value, float) and math.isnan(value):
            raise TypeRangeException(value, "a range bound may not be NaN")
        return (value, inclusive)

    @staticmethod
    def _comparable(base_type, value):
        """Value as the base type stores it: F32 values and bounds are compared at single precision"""
        if issubclass(base_type, F32Type):
            try:
                return struct.unpack("f", struct.pack("f", value))[0]
            except OverflowError:
                return math.inf if value > 0 else -math.inf
        return value

    @classmethod
    def contains(cls, val) -> bool:
        """Check that a value of the base type lies between the bounds"""
        if isinstance(val, float) and math.isnan(val):
            return cls.LOWER_BOUND is None and cls.UPPER_BOUND is None
        val = cls._comparable(cls.BASE_TYPE, val)
        if cls.LOWER_BOUND is not None:
            low = cls._comparable(cls.BASE_TYPE, cls.LOWER_BOUND[0])
            if val < low or (val == low and not cls.LOWER_BOUND[1]):
                return False
        if cls.UPPER_BOUND is not None:
            high = cls._comparable(cls.BASE_TYPE, cls.UPPER_BOUND[0])
            if val > high or (val == high and not cls.UPPER_BOUND[1]):
                return False
        return True

    @classmethod
    def describe_range(cls) -> str:
        """Describe the range in FPP notation (e.g. "U8 in [0, 10)")"""
        low = "(--" if cls.LOWER_BOUND is None else f"{'[' if cls.LOWER_BOUND[1] else '('}{cls.LOWER_BOUND[0]}"
        high = "--)" if cls.UPPER_BOUND is None else f"{cls.UPPER_BOUND[0]}{']' if cls.UPPER_BOUND[1] else ')'}"
        return f"{cls.BASE_TYPE.get_canonical_name()} in {low}, {high}"

    @classmethod
    def validate(cls, val):
        """Validates the value against the base type, then against the bounds"""
        cls.BASE_TYPE.validate(val)
        if not cls.contains(val):
            raise TypeRangeException(val, f"expected {cls.describe_range()}")

    @classmethod
    def get_canonical_name(cls):
        """Returns the fprime C++ name of the base type, which is what is serialized"""
        return cls.BASE_TYPE.get_canonical_name()

    @property
    def in_range(self):
        """Whether the held value is in range. Deserialized data is not validated and may be out of range."""
        return None if self._val is None else self.contains(self._val)
