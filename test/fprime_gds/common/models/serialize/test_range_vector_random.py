"""
Randomized tests of the range and vector types nested in every other kind of dictionary type

Each test builds random type definitions, loads them through a dictionary, and compares the GDS against encode() below, an
independent description of the F Prime serialization that does not use the GDS types.

The seed is new for each run and printed on failure. Set FPRIME_GDS_TEST_SEED to that value to repeat the run.
"""

import json
import os
import random
import struct
from pathlib import Path

import pytest

from fprime_gds.common.data_types.cmd_data import CmdData, CommandArgumentsException
from fprime_gds.common.decoders.ch_decoder import ChDecoder
from fprime_gds.common.decoders.event_decoder import EventDecoder
from fprime_gds.common.encoders.cmd_encoder import CmdEncoder
from fprime_gds.common.loaders.ch_json_loader import ChJsonLoader
from fprime_gds.common.loaders.cmd_json_loader import CmdJsonLoader
from fprime_gds.common.loaders.event_json_loader import EventJsonLoader
from fprime_gds.common.models.serialize.time_type import TimeType
from fprime_gds.common.models.serialize.type_exceptions import DeserializeException
from fprime_gds.common.utils.config_manager import ConfigManager

REF_JSON_DICTIONARY = (
    Path(__file__).resolve().parents[2] / "loaders" / "resources" / "RefTopologyDictionary.json"
)
SEED = int(os.environ.get("FPRIME_GDS_TEST_SEED") or random.SystemRandom().getrandbits(32))
ROUNDS = 20
MAX_DEPTH = 3

INTEGERS = [
    {"name": f"{'I' if signed else 'U'}{size}", "kind": "integer", "size": size, "signed": signed}
    for size in (8, 16, 32, 64)
    for signed in (False, True)
]
FLOATS = [{"name": f"F{size}", "kind": "float", "size": size} for size in (32, 64)]
LENGTHS = [integer for integer in INTEGERS if not integer["signed"]]


def integer_limits(descriptor):
    """Smallest and largest value of an integer type"""
    if descriptor["signed"]:
        return -(2 ** (descriptor["size"] - 1)), 2 ** (descriptor["size"] - 1) - 1
    return 0, 2 ** descriptor["size"] - 1


class RandomTypes:
    """Random type descriptors and definitions, with random valid and invalid values for each

    Floats are multiples of 1/8, which F32 and F64 both hold exactly: one step past a bound is always distinct from it.
    """

    count = 0

    def __init__(self, rng):
        self.rng = rng
        self.definitions = {}

    def define(self, kind, **fields):
        """Add a type definition, returning the descriptor that refers to it"""
        # Constructed types are kept for the whole test run, so that names may not repeat between tests
        RandomTypes.count += 1
        name = f"Random.{kind.capitalize()}{RandomTypes.count}"
        self.definitions[name] = {"kind": kind, "qualifiedName": name, **fields}
        return {"name": name, "kind": "qualifiedIdentifier"}

    def resolve(self, descriptor):
        """Definition or descriptor holding the content of a type"""
        while descriptor["kind"] in ("qualifiedIdentifier", "alias"):
            descriptor = (
                self.definitions[descriptor["name"]]
                if descriptor["kind"] == "qualifiedIdentifier"
                else descriptor["underlyingType"]
            )
        return descriptor

    def range(self):
        """Range admitting at least one value, with each bound inclusive, exclusive or absent"""
        base = self.rng.choice(INTEGERS + FLOATS)
        if base["kind"] == "integer":
            minimum, maximum = integer_limits(base)
            near = self.rng.randint(minimum, maximum)
            choices = [minimum, maximum, near, min(near + self.rng.randint(0, 3), maximum), self.rng.randint(minimum, maximum)]
            lower, upper = sorted(self.rng.sample(choices, 2))
        else:
            lower, upper = sorted(self.rng.randint(-80, 80) / 8 for _ in range(2))
        descriptor = {"kind": "range", "baseType": base}
        for key, value in (("lowerBound", lower), ("upperBound", upper)):
            if self.rng.random() < 0.85:
                descriptor[key] = {"value": value, "inclusive": self.rng.random() < 0.5}
        first, last = self.range_limits(descriptor)
        if first > last:
            return self.range()
        low, high = descriptor.get("lowerBound"), descriptor.get("upperBound")
        descriptor["name"] = (
            f"{base['name']} in "
            + ("(--" if low is None else f"{'[' if low['inclusive'] else '('}{low['value']}")
            + ", "
            + ("--)" if high is None else f"{high['value']}{']' if high['inclusive'] else ')'}")
        )
        return descriptor

    @staticmethod
    def range_limits(descriptor):
        """First and last value of a range"""
        integer = descriptor["baseType"]["kind"] == "integer"
        step = 1 if integer else 1 / 8
        first, last = integer_limits(descriptor["baseType"]) if integer else (-1000.0, 1000.0)
        if "lowerBound" in descriptor:
            bound = descriptor["lowerBound"]
            first = max(first, bound["value"] + (0 if bound["inclusive"] else step))
        if "upperBound" in descriptor:
            bound = descriptor["upperBound"]
            last = min(last, bound["value"] - (0 if bound["inclusive"] else step))
        return first, last

    def type(self, depth=MAX_DEPTH):
        """Random type descriptor of any kind"""
        kinds = ["range", "range", "integer", "float", "bool", "string", "enum"]
        kind = self.rng.choice(kinds + ["vector", "vector", "array", "struct", "alias"] * (depth > 0))
        if kind == "range":
            return self.range()
        if kind == "integer":
            return self.rng.choice(INTEGERS)
        if kind == "float":
            return self.rng.choice(FLOATS)
        if kind == "bool":
            return {"name": "bool", "kind": "bool", "size": 8}
        if kind == "string":
            return {"name": "string", "kind": "string", "size": self.rng.randint(1, 12)}
        if kind == "enum":
            representation = self.rng.choice(INTEGERS)
            values = self.rng.sample(range(100), self.rng.randint(1, 4))
            return self.define(
                "enum",
                representationType=representation,
                enumeratedConstants=[{"name": f"C{value}", "value": value} for value in values],
                default=f"C{values[0]}",
            )
        if kind == "vector":
            return self.vector(self.type(depth - 1))
        if kind == "array":
            return self.define("array", size=self.rng.randint(1, 3), elementType=self.type(depth - 1), default=[])
        if kind == "struct":
            members = {
                f"m{index}": {"type": self.type(depth - 1), "index": index}
                for index in range(self.rng.randint(1, 4))
            }
            return self.define("struct", members=members, default={})
        target = self.type(depth - 1)
        # As written by FPP, the underlying type is never itself an alias
        definition = self.definitions.get(target["name"], {})
        underlying = definition["underlyingType"] if definition.get("kind") == "alias" else target
        return self.define("alias", type=target, underlyingType=underlying)

    def vector(self, element_type):
        """Vector of an element type"""
        return self.define(
            "vector",
            maxSize=self.rng.randint(0, 4),
            elementType=element_type,
            lengthRepresentationType=self.rng.choice(LENGTHS),
            default=[],
        )

    def value(self, descriptor):
        """Random valid value of a type"""
        content = self.resolve(descriptor)
        kind = content["kind"]
        if kind == "integer":
            minimum, maximum = integer_limits(content)
            return self.rng.choice([minimum, maximum, self.rng.randint(minimum, maximum)])
        if kind == "float":
            return self.rng.randint(-8000, 8000) / 8
        if kind == "range":
            first, last = self.range_limits(content)
            if content["baseType"]["kind"] == "float":
                return self.rng.choice([first, last, self.rng.randint(int(first * 8), int(last * 8)) / 8])
            return self.rng.choice([first, last, self.rng.randint(first, last)])
        if kind == "bool":
            return self.rng.random() < 0.5
        if kind == "string":
            return "".join(self.rng.choices("abc XYZ019_", k=self.rng.randint(1, content["size"])))
        if kind == "enum":
            return self.rng.choice(content["enumeratedConstants"])["name"]
        if kind == "struct":
            return {name: self.value(member["type"]) for name, member in content["members"].items()}
        size = content["size"] if kind == "array" else self.rng.randint(0, content["maxSize"])
        return [self.value(content["elementType"]) for _ in range(size)]

    def invalid(self, descriptor):
        """Every way to break a random valid value by one range bound or vector size: a list of invalid values"""
        content = self.resolve(descriptor)
        kind = content["kind"]
        if kind == "range":
            first, last = self.range_limits(content)
            step = 1 if content["baseType"]["kind"] == "integer" else 1 / 8
            return [
                value
                for key, value in (("lowerBound", first - step), ("upperBound", last + step))
                if key in content
            ]
        if kind == "struct":
            return [
                {**self.value(descriptor), name: broken}
                for name, member in content["members"].items()
                for broken in self.invalid(member["type"])
            ]
        if kind not in ("array", "vector"):
            return []
        results = []
        size = content["size"] if kind == "array" else content["maxSize"]
        if kind == "vector":
            results.append([self.value(content["elementType"]) for _ in range(size + 1)])
        if size > 0:
            for broken in self.invalid(content["elementType"]):
                items = [self.value(content["elementType"]) for _ in range(size)]
                items[self.rng.randrange(size)] = broken
                results.append(items)
        return results

    def encode(self, descriptor, value):
        """F Prime serialization of a value"""
        content = self.resolve(descriptor)
        kind = content["kind"]
        if kind == "range":
            return self.encode(content["baseType"], value)
        if kind == "integer":
            return value.to_bytes(content["size"] // 8, "big", signed=content["signed"])
        if kind == "float":
            return struct.pack(">f" if content["size"] == 32 else ">d", value)
        if kind == "bool":
            return b"\xff" if value else b"\x00"
        if kind == "string":
            return struct.pack(">H", len(value)) + value.encode()
        if kind == "enum":
            constants = {item["name"]: item["value"] for item in content["enumeratedConstants"]}
            return self.encode(content["representationType"], constants[value])
        if kind == "struct":
            return b"".join(
                self.encode(member["type"], value[name]) for name, member in content["members"].items()
            )
        length = self.encode(content["lengthRepresentationType"], len(value)) if kind == "vector" else b""
        return length + b"".join(self.encode(content["elementType"], item) for item in value)


@pytest.fixture(params=range(ROUNDS))
def types(request):
    """Random types, seeded by the run and the test"""
    print(f"Repeat this run with FPRIME_GDS_TEST_SEED={SEED}")
    return RandomTypes(random.Random(f"{SEED} {request.node.name}"))


@pytest.fixture
def deployment(types, tmp_path):
    """Random arguments, and the templates of a command, event and channels that carry them"""
    arguments = [("first", types.range()), ("second", types.vector(types.type()))]
    arguments += [(f"extra{index}", types.type()) for index in range(types.rng.randint(0, 3))]
    with open(REF_JSON_DICTIONARY) as file_handle:
        contents = json.load(file_handle)
    params = [{"name": name, "type": type_, "ref": False} for name, type_ in arguments]
    contents["typeDefinitions"] += list(types.definitions.values())
    contents["commands"] = [
        {"name": "Random.demo.SET", "commandKind": "async", "opcode": 0x7000, "formalParams": params}
    ]
    contents["events"] = [
        {"name": "Random.demo.Set", "severity": "ACTIVITY_HI", "id": 0x7000, "formalParams": params,
         "format": " ".join("{}" for _ in params)}
    ]
    contents["telemetryChannels"] = [
        {"name": f"Random.demo.{name}", "type": type_, "id": 0x7000 + index, "telemetryUpdate": "always"}
        for index, (name, type_) in enumerate(arguments)
    ]
    path = tmp_path / "RandomDictionary.json"
    path.write_text(json.dumps(contents))
    return {
        "arguments": arguments,
        "command": CmdJsonLoader(str(path)).construct_dicts(None)[1]["Random.demo.SET"],
        "events": EventJsonLoader(str(path)).construct_dicts(None)[0],
        "channels": ChJsonLoader(str(path)).construct_dicts(None)[0],
    }


def as_input(value):
    """Command argument as the GDS supplies it: scalars as text, the rest as JSON"""
    return json.dumps(value) if isinstance(value, (dict, list)) else str(value)


def test_command_encoding(types, deployment):
    """A command with valid arguments is sent with exactly the expected argument bytes"""
    values = [types.value(type_) for _, type_ in deployment["arguments"]]
    command = CmdData(tuple(as_input(value) for value in values), deployment["command"])
    assert [argument.val for argument in command.get_args()] == values
    expected = b"".join(types.encode(type_, value) for (_, type_), value in zip(deployment["arguments"], values))
    opcode = ConfigManager().get_type("FwOpcodeType")(0x7000).serialize()
    assert CmdEncoder().encode_api(command).endswith(opcode + expected)


def test_invalid_command_arguments(types, deployment):
    """A command is rejected when one value in it is one step outside a range, or a vector has one member too many"""
    values = [types.value(type_) for _, type_ in deployment["arguments"]]
    for index, (_, type_) in enumerate(deployment["arguments"]):
        for broken in types.invalid(type_):
            arguments = [as_input(value) for value in values]
            arguments[index] = as_input(broken)
            with pytest.raises(CommandArgumentsException):
                CmdData(tuple(arguments), deployment["command"])


def test_downlink_decoding(types, deployment):
    """Events and channels are decoded to the values the expected bytes were made from"""
    time = TimeType(time_base=2, time_context=0, seconds=1, useconds=2).serialize()
    values = [types.value(type_) for _, type_ in deployment["arguments"]]
    encoded = [types.encode(type_, value) for (_, type_), value in zip(deployment["arguments"], values)]

    event_id = ConfigManager().get_type("FwEventIdType")(0x7000).serialize()
    (event,) = EventDecoder(deployment["events"]).decode_api(event_id + time + b"".join(encoded))
    assert [argument.val for argument in event.get_args()] == values

    channel_id = ConfigManager().get_type("FwChanIdType")
    packet = b"".join(
        channel_id(0x7000 + index).serialize() + time + data for index, data in enumerate(encoded)
    )
    # Channels in one packet: each must take exactly its own bytes for the next to be found
    channels = ChDecoder(deployment["channels"]).decode_api(packet)
    assert [channel.get_val() for channel in channels] == values


def test_truncated_vectors(types, deployment):
    """A vector missing its last byte is an error rather than a shorter vector"""
    name, type_ = deployment["arguments"][1]
    encoded = types.encode(type_, types.value(type_))
    vector = deployment["channels"][0x7001].get_type_obj()()
    with pytest.raises(DeserializeException):
        vector.deserialize(encoded[:-1], 0)
