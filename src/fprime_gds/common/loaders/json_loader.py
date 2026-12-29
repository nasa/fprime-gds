"""
json_loader.py:

Base class for all loaders that load dictionaries from json dictionaries

@author thomas-bc
"""

import json
from typing import Optional

from fprime_gds.common.models.serialize.array_type import ArrayType
from fprime_gds.common.models.serialize.bool_type import BoolType
from fprime_gds.common.models.serialize.enum_type import EnumType
import fprime_gds.common.models.serialize.numerical_types as numerical_types
from fprime_gds.common.models.serialize.range_type import RangeType
from fprime_gds.common.models.serialize.serializable_type import SerializableType
from fprime_gds.common.models.serialize.string_type import StringType
from fprime_gds.common.models.serialize.type_base import DictionaryType
from fprime_gds.common.models.serialize.type_exceptions import TypeException
from fprime_gds.common.models.serialize.vector_type import VectorType

from fprime_gds.common.utils.string_util import preprocess_fpp_format_str
from fprime_gds.common.loaders import dict_loader
from fprime_gds.common.data_types.exceptions import GdsDictionaryParsingException


# Mapping from primitive type name in JSON dictionary to Python type
PRIMITIVE_TYPE_MAP = {
    "I8": numerical_types.I8Type,
    "I16": numerical_types.I16Type,
    "I32": numerical_types.I32Type,
    "I64": numerical_types.I64Type,
    "U8": numerical_types.U8Type,
    "U16": numerical_types.U16Type,
    "U32": numerical_types.U32Type,
    "U64": numerical_types.U64Type,
    "F32": numerical_types.F32Type,
    "F64": numerical_types.F64Type,
    "bool": BoolType,
}


class JsonLoader(dict_loader.DictLoader):
    """Class to help load JSON dictionaries"""

    # Cache parsed type objects at the class level so they can be reused across subclasses
    parsed_types: dict[str, DictionaryType] = {}

    def __init__(self, json_file: str):
        """
        Constructor

        Returns:
            An initialized loader object
        """
        super().__init__()
        self.json_file = json_file
        with open(json_file, "r") as f:
            self.json_dict = json.load(f)

    def get_versions(self):
        """
        Get the framework and project versions of the dictionary

        Returns:
            A tuple of the framework and project versions
        """
        if "metadata" not in self.json_dict:
            raise GdsDictionaryParsingException(
                f"Dictionary has no metadata field: {self.json_file}"
            )
        return (
            self.json_dict["metadata"].get("frameworkVersion", "unknown"),
            self.json_dict["metadata"].get("projectVersion", "unknown"),
        )

    def get_metadata(self):
        """Get the metadata field of the JSON dictionary

        Raises:
            GdsDictionaryParsingException: if the dictionary has no metadata field
        """
        if "metadata" not in self.json_dict:
            raise GdsDictionaryParsingException(
                f"Dictionary has no metadata field: {self.json_file}"
            )
        return self.json_dict["metadata"]

    def parse_type(self, type_dict: dict) -> DictionaryType:
        """Parses a type entry in the dictionary (e.g. argument of an event) into a BaseType object.
        This method handles primitive types, strings, range types, and references to type definitions.
        Uses a cache to avoid re-parsing types that have already been processed.

        For parsing a typeDefinition entry, use parse_type_definition().
        """
        type_name: str | None = type_dict.get("name", None)

        if type_name is None:
            raise GdsDictionaryParsingException(
                f"Dictionary entry has no `name` field: {str(type_dict)}"
            )

        if type_dict.get("kind") == "range":
            return self.construct_range_type(type_name, type_dict)

        if type_name in PRIMITIVE_TYPE_MAP:
            return PRIMITIVE_TYPE_MAP[type_name]

        if type_name == "string":
            return StringType.construct_type(
                f'String_{type_dict["size"]}', type_dict["size"]
            )

        # Check if type has already been parsed
        if type_name in self.parsed_types:
            return self.parsed_types[type_name]

        # Parse new enum/array/serializable types
        this_type_def = None
        for type_def in self.json_dict.get("typeDefinitions", []):
            if type_name == type_def.get("qualifiedName"):
                this_type_def = type_def
                break
        else:
            raise GdsDictionaryParsingException(
                f"Dictionary type name has no corresponding type definition: {type_name}"
            )
        return self.parse_type_definition(this_type_def)

    def parse_type_definition(self, type_def: dict) -> DictionaryType:
        """
        Parse a type definition dictionary into a DictionaryType object.

        This method constructs DictionaryType based on a type definition JSON entry.
        The key difference with parse_type() is that this method processes complete type
        definitions from the 'typeDefinitions' section, while parse_type() handles type
        references from other parts of the dictionary (e.g. command arguments fields).

        Args:
            type_def (dict): A dictionary containing the type definition with fields:
                - qualifiedName: The fully qualified name of the type
                - kind: The type kind (alias, array, vector, enum, struct)
                - Additional fields specific to each kind
        Returns:
            DictionaryType: An instance of the appropriate DictionaryType subclass
                (ArrayType, EnumType, SerializableType, etc.)
        Raises:
            GdsDictionaryParsingException: If the type definition is missing required fields
                                           (qualifiedName) or has an unknown/unsupported kind
        """

        type_name: str | None = type_def.get("qualifiedName", None)

        if type_name is None:
            raise GdsDictionaryParsingException(
                f"Type definition has no `qualifiedName` field: {str(type_def)}"
            )

        if type_name in self.parsed_types:
            return self.parsed_types[type_name]

        if type_def.get("kind") == "alias":
            return self.parse_type(type_def.get("underlyingType"))

        if type_def.get("kind") == "array":
            return self.construct_array_type(type_name, type_def)

        if type_def.get("kind") == "vector":
            return self.construct_vector_type(type_name, type_def)

        if type_def.get("kind") == "enum":
            return self.construct_enum_type(type_name, type_def)

        if type_def.get("kind") == "struct":
            return self.construct_serializable_type(type_name, type_def)

        raise GdsDictionaryParsingException(
            f"Type definition has unknown kind {str(type_def)}"
        )

    def construct_enum_type(self, type_name: str, qualified_type: dict) -> EnumType:
        """
        Constructs an EnumType object of the given type name and qualified type dictionary.
        Caches the constructed EnumType object in the parsed_types dictionary.

        Args:
            type_name (str): The name of the enum type.
            qualified_type (dict): A dictionary containing the qualified type information.

        Returns:
            EnumType: The constructed EnumType object.

        """
        enum_dict = {}
        for member in qualified_type.get("enumeratedConstants"):
            enum_dict[member["name"]] = member.get("value")
        default = get_unqualified_name(qualified_type.get("default", "")) if qualified_type.get("default") else None
        enum_type = EnumType.construct_type(
            type_name,
            enum_dict,
            PRIMITIVE_TYPE_MAP[qualified_type["representationType"].get("name")],
            default
        )
        self.parsed_types[type_name] = enum_type
        return enum_type

    def construct_array_type(self, type_name: str, qualified_type: dict) -> ArrayType:
        """
        Constructs an ArrayType object based on the given type name and qualified type dictionary.
        Caches the constructed ArrayType object in the parsed_types dictionary.

        Args:
            type_name (str): The name of the array type.
            qualified_type (dict): The qualified type dictionary containing information about the array type.

        Returns:
            ArrayType: The constructed ArrayType object.

        """
        array_type = ArrayType.construct_type(
            type_name,
            self.parse_type(qualified_type.get("elementType")),
            qualified_type.get("size"),
            JsonLoader.preprocess_format_str(
                qualified_type["elementType"].get("format", "{}")
            ),
            qualified_type.get("default"),
        )
        self.parsed_types[type_name] = array_type
        return array_type

    def construct_vector_type(self, type_name: str, qualified_type: dict) -> VectorType:
        """
        Constructs a VectorType object based on the given type name and qualified type dictionary.
        Caches the constructed VectorType object in the parsed_types dictionary.

        Args:
            type_name (str): The name of the vector type.
            qualified_type (dict): The qualified type dictionary containing information about the vector type.

        Returns:
            VectorType: The constructed VectorType object.
        """
        try:
            vector_type = VectorType.construct_type(
                type_name,
                self.parse_type(qualified_type["elementType"]),
                qualified_type["maxSize"],
                self.parse_type(qualified_type["lengthRepresentationType"]),
                JsonLoader.preprocess_format_str(
                    qualified_type.get(
                        "format", qualified_type["elementType"].get("format", "{}")
                    )
                ),
                qualified_type.get("default"),
            )
        except (KeyError, TypeException) as exc:
            raise GdsDictionaryParsingException(
                f"Invalid vector type definition {type_name}: {exc}"
            )
        self.parsed_types[type_name] = vector_type
        return vector_type

    def construct_range_type(self, type_name: str, type_dict: dict) -> RangeType:
        """
        Constructs a RangeType object from a range type descriptor. A range type descriptor is not a type definition:
        it appears wherever a type is used, carrying its base type and bounds. An absent bound is unbounded.
        Caches the constructed RangeType object in the parsed_types dictionary.

        Args:
            type_name (str): The name of the range type (e.g. "U8 in [0, 10)").
            type_dict (dict): The range type descriptor.

        Returns:
            RangeType: The constructed RangeType object.
        """
        try:
            bounds = [
                None if bound is None else (bound["value"], bound["inclusive"])
                for bound in (type_dict.get("lowerBound"), type_dict.get("upperBound"))
            ]
            range_type = RangeType.construct_type(
                type_name, self.parse_type(type_dict["baseType"]), *bounds
            )
        except (KeyError, TypeError, TypeException, AssertionError) as exc:
            raise GdsDictionaryParsingException(
                f"Invalid range type descriptor {type_name}: {exc}"
            )
        self.parsed_types[type_name] = range_type
        return range_type

    def construct_serializable_type(
        self, type_name: str, qualified_type: dict
    ) -> SerializableType:
        """
        Constructs a SerializableType based on the given type name and qualified type dictionary.
        Caches the constructed SerializableType object in the parsed_types dictionary.

        Args:
            type_name (str): The name of the serializable type.
            qualified_type (dict): The qualified type dictionary containing information about the type.

        Returns:
            SerializableType: The constructed serializable type.

        """
        # Note on struct_members: the order of the members list matter when calling construct_type() below.
        # It should be ordered by incrementing index which corresponds to the order in the FPP declaration
        # The JSON dictionary ordering is not guaranteed, so we use a dict() to sort by index below.
        struct_members = {}
        for name, member_dict in qualified_type.get("members").items():
            member_type_dict = member_dict["type"]
            member_type_obj = self.parse_type(member_type_dict)

            # For member arrays (declared inline, so we create a type on the fly)
            if member_dict.get("size") is not None:
                member_type_obj = ArrayType.construct_type(
                    f"Array_{member_type_obj.__name__}_{member_dict['size']}",
                    member_type_obj,
                    member_dict["size"],
                    JsonLoader.preprocess_format_str(
                        member_dict["type"].get("format", "{}")
                    ),
                )
            fmt_str = JsonLoader.preprocess_format_str(
                member_dict.get("format", "{}")
            )
            description = member_dict.get("annotation", "")
            member_index = member_dict["index"]
            if member_index in struct_members:
                raise KeyError(
                    f"Invalid dictionary: Duplicate index {member_index} in serializable type {type_name}"
                )
            struct_members[member_index] = (name, member_type_obj, fmt_str, description)

        # Construct the serializable type with list of members sorted by index
        ser_type = SerializableType.construct_type(
            type_name,
            [struct_members[i] for i in sorted(struct_members.keys())],
            qualified_type.get("default"),
        )
        self.parsed_types[type_name] = ser_type
        return ser_type

    @staticmethod
    def preprocess_format_str(format_str: Optional[str]) -> Optional[str]:
        """Preprocess format strings before using them in Python format function
        Internally, this converts FPP-style format strings to Python-style format strings

        Args:
            format_str (str): FPP-style format string

        Returns:
            str: Python-style format string
        """
        if format_str is None:
            return None
        return preprocess_fpp_format_str(format_str)


def get_unqualified_name(qualified_name: str) -> str:
    """Get the unqualified name from a fully qualified name.

    For example, given "Module.Submodule.TypeName", this function returns "TypeName".
    Names without qualification are returned as-is.

    Args:
        qualified_name (str): Fully qualified name (e.g. Component.TypeName)
    Returns:
        str: Unqualified name (e.g. TypeName)
    """
    return qualified_name.split(".")[-1]