"""
Tests the range and vector types, and their integration with the other types and the JSON dictionary loader
"""

import copy
import json
from pathlib import Path

import pytest

from fprime_gds.common.data_types.cmd_data import CmdData
from fprime_gds.common.loaders.cmd_json_loader import CmdJsonLoader
from fprime_gds.common.loaders.json_loader import (
    GdsDictionaryParsingException,
    JsonLoader,
)
from fprime_gds.common.models.serialize.array_type import ArrayType
from fprime_gds.common.models.serialize.enum_type import EnumType
from fprime_gds.common.models.serialize.numerical_types import (
    F32Type,
    F64Type,
    I16Type,
    U8Type,
    U16Type,
    U32Type,
)
from fprime_gds.common.models.serialize.range_type import RangeType
from fprime_gds.common.models.serialize.serializable_type import SerializableType
from fprime_gds.common.models.serialize.string_type import StringType
from fprime_gds.common.models.serialize.type_exceptions import (
    DeserializeException,
    NotInitializedException,
    TypeMismatchException,
    TypeRangeException,
    VectorSizeException,
)
from fprime_gds.common.models.serialize.vector_type import VectorType

REF_JSON_DICTIONARY = (
    Path(__file__).resolve().parents[2]
    / "loaders"
    / "resources"
    / "RefTopologyDictionary.json"
)

U8 = {"name": "U8", "kind": "integer", "size": 8, "signed": False}
F32 = {"name": "F32", "kind": "float", "size": 32}


def bound(value, inclusive):
    return {"value": value, "inclusive": inclusive}


@pytest.mark.parametrize(
    "base, lower, upper, valid, invalid",
    [
        (U8Type, (0, True), (10, False), [0, 5, 9], [10, 11, 255]),
        (U8Type, (0, False), (10, True), [1, 10], [0, 11]),
        (I16Type, (-10, True), (10, True), [-10, 0, 10], [-11, 11]),
        (U32Type, (1000, True), None, [1000, 2**32 - 1], [0, 999]),
        (I16Type, None, (0, False), [-32768, -1], [0, 1]),
        (U8Type, None, None, [0, 255], []),
        (F64Type, (0.0, False), (1.0, True), [1e-300, 0.5, 1.0], [0.0, -0.5, 1.5]),
        (F32Type, (0.0, True), (0.1, True), [0.0, 0.1], [0.11, -0.01]),
    ],
)
def test_range_bounds(base, lower, upper, valid, invalid):
    """Inclusive, exclusive and missing bounds each limit the values of the base type"""
    range_type = RangeType.construct_type(f"Bounds{base.__name__}{lower}{upper}", base, lower, upper)
    for value in valid:
        instance = range_type(value)
        assert instance.val == value or base is F32Type
        assert instance.in_range
    for value in invalid:
        with pytest.raises(TypeRangeException):
            range_type(value)
        with pytest.raises(TypeRangeException):
            range_type().val = value


def test_range_is_base_type():
    """A range type is used and serialized exactly as its base type"""
    range_type = RangeType.construct_type("U16 in [256, 1000]", U16Type, (256, True), (1000, True))
    assert issubclass(range_type, U16Type) and issubclass(range_type, RangeType)
    assert range_type.BASE_TYPE is U16Type
    assert range_type.get_canonical_name() == U16Type.get_canonical_name()
    assert range_type.getMaxSize() == U16Type.getMaxSize()
    assert range_type.describe_range() == "U16 in [256, 1000]"
    assert range_type(513).serialize() == U16Type(513).serialize() == b"\x02\x01"
    instance = range_type()
    with pytest.raises(NotInitializedException):
        instance.serialize()
    instance.deserialize(b"\xff\x02\x01", 1)
    assert instance.val == 513 and instance.getSize() == 2
    assert instance == range_type(513)


def test_range_base_type_limits_still_apply():
    """Values outside the base type, or of the wrong python type, fail as they do for the base type"""
    range_type = RangeType.construct_type("U8 in [5, --)", U8Type, (5, True), None)
    for value in (256, -1):
        with pytest.raises(TypeRangeException):
            range_type(value)
    for value in ("5", 5.0):
        with pytest.raises(TypeMismatchException):
            range_type(value)


def test_range_deserialize_out_of_range():
    """Out-of-range downlinked data is still decoded, and is flagged rather than dropped"""
    range_type = RangeType.construct_type("U8 in [0, 10]", U8Type, (0, True), (10, True))
    instance = range_type()
    assert instance.in_range is None
    instance.deserialize(b"\x7f", 0)
    assert instance.val == 127
    assert instance.in_range is False


@pytest.mark.parametrize(
    "base, lower, upper, error",
    [
        (U8Type, (10, True), (0, True), TypeRangeException),
        (U8Type, (5, True), (5, False), TypeRangeException),
        (F64Type, (float("nan"), True), None, TypeRangeException),
        (U8Type, (0.5, True), None, TypeMismatchException),
        (U8Type, (0, 1), None, TypeMismatchException),
        (U8Type, 0, None, TypeMismatchException),
        (StringType, (0, True), None, TypeMismatchException),
    ],
)
def test_range_construction_errors(base, lower, upper, error):
    """Empty ranges, malformed bounds and non-numerical base types are rejected"""
    with pytest.raises(error):
        RangeType.construct_type(f"Bad{base.__name__}{lower}{upper}", base, lower, upper)


def test_range_of_range_rejected():
    range_type = RangeType.construct_type("U8 in [0, 50]", U8Type, (0, True), (50, True))
    with pytest.raises(TypeMismatchException):
        RangeType.construct_type("Nested range", range_type, (0, True), (10, True))


def test_vector_nominal():
    """Vectors hold zero to the maximum number of members, serialized as a length then the members"""
    vector_type = VectorType.construct_type("TestVector", U8Type, 3, U16Type, default=[1, 2])
    assert vector_type.MAX_SIZE == 3 and vector_type.DEFAULT == [1, 2]
    assert vector_type.getMaxSize() == 5
    for values, expected in [
        ([], b"\x00\x00"),
        ([7], b"\x00\x01\x07"),
        ([1, 2, 3], b"\x00\x03\x01\x02\x03"),
    ]:
        instance = vector_type(values)
        assert instance.val == values and len(instance) == len(values)
        assert [item.val for item in instance] == values
        assert instance.serialize() == expected
        assert instance.getSize() == len(expected)
        decoded = vector_type()
        decoded.deserialize(b"\xaa" + expected + b"\xbb", 1)
        assert decoded.val == values and decoded == instance
        assert decoded.getSize() == len(expected)
    assert vector_type((4, 5)).val == [4, 5]
    jsonable = vector_type([1, 2]).to_jsonable()
    assert jsonable["values"] == [1, 2] and jsonable["max_size"] == 3
    json.dumps(jsonable)


def test_vector_off_nominal():
    vector_type = VectorType.construct_type("TestVectorErrors", U8Type, 2, U8Type)
    with pytest.raises(VectorSizeException):
        vector_type([1, 2, 3])
    with pytest.raises(TypeRangeException):
        vector_type([1, 256])
    with pytest.raises(TypeMismatchException):
        vector_type(["1"])
    with pytest.raises(TypeMismatchException):
        vector_type(1)
    with pytest.raises(NotInitializedException):
        vector_type().serialize()
    assert vector_type().val is None and len(vector_type()) == 0
    with pytest.raises(DeserializeException):
        vector_type().deserialize(b"\x03\x01\x02\x03", 0)  # Length exceeds the maximum size
    with pytest.raises(DeserializeException):
        vector_type().deserialize(b"\x02\x01", 0)  # Fewer members than the length


@pytest.mark.parametrize(
    "member, max_size, length, error",
    [
        (U8Type, 256, U8Type, TypeRangeException),
        (U8Type, -1, U8Type, TypeRangeException),
        (U8Type, "3", U8Type, TypeMismatchException),
        (U8Type, 3, F32Type, TypeMismatchException),
        (int, 3, U8Type, TypeMismatchException),
    ],
)
def test_vector_construction_errors(member, max_size, length, error):
    with pytest.raises(error):
        VectorType.construct_type(f"BadVector{max_size}{length.__name__}", member, max_size, length)


def test_vector_with_existing_types():
    """Vectors of ranges, enumerations, strings, arrays and structs, and vectors inside arrays and structs"""
    percent = RangeType.construct_type("U8 in [0, 100]", U8Type, (0, True), (100, True))
    choice = EnumType.construct_type("VecChoice", {"A": 0, "B": 1}, U8Type)
    string = StringType.construct_type("VecString", 8)
    pair = ArrayType.construct_type("VecPair", U8Type, 2, "{}")

    percents = VectorType.construct_type("VecPercents", percent, 2, U8Type)
    assert percents([0, 100]).serialize() == b"\x02\x00\x64"
    with pytest.raises(TypeRangeException):
        percents([0, 101])

    choices = VectorType.construct_type("VecChoices", choice, 2, U8Type)
    assert choices(["A", "B"]).serialize() == b"\x02\x00\x01"

    strings = VectorType.construct_type("VecStrings", string, 2, U8Type)
    encoded = strings(["a", "bcd"]).serialize()
    assert encoded == b"\x02\x00\x01a\x00\x03bcd"
    decoded = strings()
    decoded.deserialize(encoded, 0)
    assert decoded.val == ["a", "bcd"] and decoded.getSize() == len(encoded)

    pairs = VectorType.construct_type("VecPairs", pair, 2, U8Type)
    assert pairs([[1, 2], [3, 4]]).serialize() == b"\x02\x01\x02\x03\x04"

    struct = SerializableType.construct_type(
        "VecStruct",
        [("level", percent, "{}", ""), ("values", percents, "{}", ""), ("after", U8Type, "{}", "")],
    )
    value = {"level": 50, "values": [1], "after": 9}
    encoded = struct(value).serialize()
    assert encoded == b"\x32\x01\x01\x09"
    decoded = struct()
    decoded.deserialize(encoded, 0)
    assert decoded.val == value
    with pytest.raises(TypeRangeException):
        struct({"level": 101, "values": [], "after": 0})
    with pytest.raises(VectorSizeException):
        struct({"level": 1, "values": [1, 2, 3], "after": 0})

    array = ArrayType.construct_type("VecArray", percents, 2, "{}")
    encoded = array([[1, 2], []]).serialize()
    assert encoded == b"\x02\x01\x02\x00"
    decoded = array()
    decoded.deserialize(encoded, 0)
    assert decoded.val == [[1, 2], []]

    nested = VectorType.construct_type("VecNested", percents, 2, U8Type)
    assert nested([[1], [2, 3]]).serialize() == b"\x02\x01\x01\x02\x02\x03"


@pytest.fixture
def dictionary(tmp_path):
    """Reference dictionary extended with range and vector types and a command using them"""
    with open(REF_JSON_DICTIONARY) as file_handle:
        contents = json.load(file_handle)
    percent = {
        "name": "U8 in [0, 100]",
        "kind": "range",
        "baseType": U8,
        "lowerBound": bound(0, True),
        "upperBound": bound(100, True),
    }
    contents["typeDefinitions"] += [
        {
            "kind": "vector",
            "qualifiedName": "Test.Percents",
            "maxSize": 3,
            "elementType": percent,
            "lengthRepresentationType": {"name": "U16", "kind": "integer", "size": 16, "signed": False},
            "default": [1, 2],
            "annotation": "Vector of range members",
        },
        {
            "kind": "alias",
            "qualifiedName": "Test.Percent",
            "type": percent,
            "underlyingType": percent,
        },
        {
            "kind": "struct",
            "qualifiedName": "Test.Holder",
            "members": {
                "level": {"type": percent, "index": 0},
                "values": {"type": {"name": "Test.Percents", "kind": "qualifiedIdentifier"}, "index": 1},
            },
            "default": {"level": 0, "values": []},
        },
    ]
    contents["commands"].append(
        {
            "name": "Test.demo.SET",
            "commandKind": "async",
            "opcode": 0x7000,
            "formalParams": [
                {"name": "level", "type": percent, "ref": False},
                {"name": "aliased", "type": {"name": "Test.Percent", "kind": "qualifiedIdentifier"}, "ref": False},
                {"name": "values", "type": {"name": "Test.Percents", "kind": "qualifiedIdentifier"}, "ref": False},
                {"name": "holder", "type": {"name": "Test.Holder", "kind": "qualifiedIdentifier"}, "ref": False},
            ],
        }
    )
    path = tmp_path / "RangeVectorDictionary.json"
    path.write_text(json.dumps(contents))
    return str(path)


def test_loader_range_descriptor(dictionary):
    loader = JsonLoader(dictionary)
    descriptor = {
        "name": "F32 in (0.0, 10.0]",
        "kind": "range",
        "baseType": F32,
        "lowerBound": bound(0.0, False),
        "upperBound": bound(10.0, True),
    }
    range_type = loader.parse_type(descriptor)
    assert issubclass(range_type, RangeType) and issubclass(range_type, F32Type)
    assert range_type.LOWER_BOUND == (0.0, False) and range_type.UPPER_BOUND == (10.0, True)
    assert loader.parse_type(copy.deepcopy(descriptor)) is range_type

    unbounded = loader.parse_type({"name": "U8 in [7, --)", "kind": "range", "baseType": U8, "lowerBound": bound(7, True)})
    assert unbounded.LOWER_BOUND == (7, True) and unbounded.UPPER_BOUND is None
    assert unbounded(255).val == 255

    for bad in (
        {"name": "U8 in [9, 1]", "kind": "range", "baseType": U8, "lowerBound": bound(9, True), "upperBound": bound(1, True)},
        {"name": "U8 in [1, ?]", "kind": "range", "baseType": U8, "upperBound": {"value": 1}},
        {"name": "U8 without base", "kind": "range"},
        {"name": "string in [0, 1]", "kind": "range", "baseType": {"name": "string", "kind": "string", "size": 4}},
    ):
        with pytest.raises(GdsDictionaryParsingException):
            loader.parse_type(bad)


def test_loader_vector_definition(dictionary):
    loader = JsonLoader(dictionary)
    vector_type = loader.parse_type({"name": "Test.Percents", "kind": "qualifiedIdentifier"})
    assert issubclass(vector_type, VectorType)
    assert vector_type.MAX_SIZE == 3 and vector_type.LENGTH_TYPE is U16Type
    assert vector_type.DEFAULT == [1, 2]
    assert issubclass(vector_type.MEMBER_TYPE, RangeType)
    assert vector_type(vector_type.DEFAULT).serialize() == b"\x00\x02\x01\x02"

    alias = loader.parse_type({"name": "Test.Percent", "kind": "qualifiedIdentifier"})
    assert issubclass(alias, RangeType) and alias.UPPER_BOUND == (100, True)

    holder = loader.parse_type({"name": "Test.Holder", "kind": "qualifiedIdentifier"})
    assert holder({"level": 100, "values": [0, 100]}).serialize() == b"\x64\x00\x02\x00\x64"

    with pytest.raises(GdsDictionaryParsingException):
        loader.construct_vector_type("Test.NoSize", {"kind": "vector", "elementType": U8, "lengthRepresentationType": U8})
    with pytest.raises(GdsDictionaryParsingException):
        loader.construct_vector_type(
            "Test.TooBig", {"kind": "vector", "elementType": U8, "lengthRepresentationType": U8, "maxSize": 1000}
        )


def test_command_arguments(dictionary):
    """Commands validate range and vector arguments supplied as the GDS supplies them: strings and JSON"""
    _, name_dict, _ = CmdJsonLoader(dictionary).construct_dicts(None)
    template = name_dict["Test.demo.SET"]
    command = CmdData(("100", "0x10", "[1, 2, 3]", '{"level": 5, "values": []}'), template)
    assert [arg.val for arg in command.get_args()] == [100, 16, [1, 2, 3], {"level": 5, "values": []}]
    for arguments in (
        ("101", "0", "[]", '{"level": 5, "values": []}'),
        ("0", "0", "[1, 2, 3, 4]", '{"level": 5, "values": []}'),
        ("0", "0", "[101]", '{"level": 5, "values": []}'),
        ("0", "0", "[]", '{"level": 500, "values": []}'),
    ):
        with pytest.raises(Exception):
            CmdData(arguments, template)


def test_range_integer_interval_without_values_rejected():
    """Integer ranges whose bounds admit no integer are rejected"""
    with pytest.raises(TypeRangeException):
        RangeType.construct_type("U8 in (3, 4)", U8Type, (3, False), (4, False))
    assert RangeType.construct_type("U8 in (3, 5)", U8Type, (3, False), (5, False))(4).val == 4


def test_range_integral_float_bound_accepted():
    """Integer bounds written as integral floats are accepted; fractional ones are not"""
    range_type = RangeType.construct_type("U8 in [0, 10.0]", U8Type, (0, True), (10.0, True))
    assert range_type.UPPER_BOUND == (10, True)
    with pytest.raises(TypeMismatchException):
        RangeType.construct_type("U8 in [0, 10.5]", U8Type, (0, True), (10.5, True))


def test_vector_default_larger_than_maximum_rejected():
    """A default with more members than the maximum size is rejected"""
    with pytest.raises(TypeRangeException):
        VectorType.construct_type("OversizedDefault", U8Type, 2, U16Type, default=[1, 2, 3])
