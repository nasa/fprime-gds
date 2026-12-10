"""Representation of vector types: a variable number of like members up to a maximum size

A vector serializes as its length, using the length representation type of the vector, followed by that many members.
"""

from .numerical_types import IntegerType
from .type_base import BaseType, DictionaryType, Endianness
from .type_exceptions import (
    DeserializeException,
    NotInitializedException,
    TypeMismatchException,
    TypeRangeException,
    VectorSizeException,
)


class VectorType(DictionaryType):
    """Variable-size vector type representation

    Class properties set on each constructed sub-type:
        MEMBER_TYPE: type of the members of the vector
        MAX_SIZE: maximum number of members
        LENGTH_TYPE: integer type used to serialize the number of members
        FORMAT: format string applied to each member
        DEFAULT: default value (list)
    """

    @classmethod
    def construct_type(cls, name, member_type, max_size, length_type, format="{}", default=None):
        """Constructs a vector sub-type

        Args:
            name: name of the vector subtype
            member_type: type of the members of the vector subtype
            max_size: maximum number of members
            length_type: integer type used to serialize the number of members
            format: format string for members of the vector subtype
            default [list]: default value for the vector
        """
        if not isinstance(member_type, type) or not issubclass(member_type, BaseType):
            raise TypeMismatchException(BaseType, member_type)
        if not isinstance(length_type, type) or not issubclass(length_type, IntegerType):
            raise TypeMismatchException(IntegerType, length_type)
        if isinstance(max_size, bool) or not isinstance(max_size, int):
            raise TypeMismatchException(int, type(max_size))
        if max_size < 0 or max_size > length_type.range()[1]:
            raise TypeRangeException(
                max_size, f"maximum size of vector {name} must fit {length_type.__name__}"
            )
        if default is not None and (not isinstance(default, (tuple, list)) or len(default) > max_size):
            raise TypeRangeException(max_size, f"default of vector {name} must be a list of at most {max_size} members")
        return DictionaryType.construct_type(
            cls,
            name,
            MEMBER_TYPE=member_type,
            MAX_SIZE=max_size,
            LENGTH_TYPE=length_type,
            FORMAT=format,
            DEFAULT=default,
        )

    @classmethod
    def validate(cls, val):
        """Validates the size of the vector and each of its members"""
        if not isinstance(val, (tuple, list)):
            raise TypeMismatchException(list, type(val))
        if len(val) > cls.MAX_SIZE:
            raise VectorSizeException(cls.__name__, len(val), cls.MAX_SIZE)
        for item in val:
            cls.MEMBER_TYPE.validate(item)

    @property
    def val(self) -> list:
        """Python-native value: a list of the python-native values of the members"""
        if self._val is None:
            return None
        return [item.val for item in self._val]

    @val.setter
    def val(self, val: list):
        """Sets the members from a list of python-native values"""
        self.validate(val)
        self._val = [self.MEMBER_TYPE(item) for item in val]

    @property
    def formatted_val(self) -> list:
        """Members formatted with FORMAT. Complex members supply their own formatted value."""
        return [
            item.formatted_val if hasattr(item, "formatted_val") else self.FORMAT.format(item.val)
            for item in self._val
        ]

    def to_jsonable(self):
        """JSONable vector object format"""
        return {
            "name": self.__class__.__name__,
            "type": self.__class__.__name__,
            "max_size": self.MAX_SIZE,
            "format": self.FORMAT,
            "value_type": repr(self.MEMBER_TYPE()),
            "values": self.val,
        }

    def serialize(self, mode: Endianness = Endianness.BIG):
        """Serializes the number of members followed by each member"""
        if self._val is None:
            raise NotInitializedException(type(self))
        length = self.LENGTH_TYPE(len(self._val)).serialize(mode=mode)
        return length + b"".join(item.serialize(mode=mode) for item in self._val)

    def deserialize(self, data, offset, mode: Endianness = Endianness.BIG):
        """Deserializes the number of members, then that many members"""
        length = self.LENGTH_TYPE()
        length.deserialize(data, offset, mode=mode)
        if length.val < 0 or length.val > self.MAX_SIZE:
            raise DeserializeException(
                f"Vector {self.__class__.__name__} has size {length.val}, maximum is {self.MAX_SIZE}"
            )
        offset += length.getSize()
        values = []
        for index in range(length.val):
            try:
                item = self.MEMBER_TYPE()
                item.deserialize(data, offset, mode=mode)
                offset += item.getSize()
                values.append(item)
            except Exception as exc:
                raise DeserializeException(f"Vector index {index} failed to deserialize: {exc}")
        self._val = values

    def getSize(self):
        """Size in bytes of the serialized length and the current members"""
        return self.LENGTH_TYPE.getSize() + sum(item.getSize() for item in self._val)

    @classmethod
    def getMaxSize(cls):
        """Maximum size in bytes: the serialized length and MAX_SIZE members"""
        return cls.LENGTH_TYPE.getSize() + cls.MEMBER_TYPE.getMaxSize() * cls.MAX_SIZE

    def __iter__(self):
        """Allow the vector object to be iterated"""
        return iter(self._val)

    def __len__(self):
        """Number of members currently held"""
        return 0 if self._val is None else len(self._val)
