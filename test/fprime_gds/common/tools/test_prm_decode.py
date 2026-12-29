import json
import tempfile
from pathlib import Path
import pytest
import zlib
from fprime_gds.common.tools.params import (
    convert_json,
    decode_dat_to_params,
    main_decode,
    params_to_json,
    params_to_text,
    params_to_csv,
)
from fprime_gds.common.loaders.prm_json_loader import PrmJsonLoader
from fprime_gds.common.utils.cleanup import globals_cleanup

# helper function for crc header computation
def add_crc_header(param_data: bytes) -> bytes:
    """
    Add CRC32 header to parameter data.

    Computes the CRC32 checksum matching PrmDb's expected format
    and prepends it as a 4-byte big-endian header.

    Args:
        param_data: Parameter records (delimiters + sizes + IDs + values)

    Returns:
        Complete .dat file format: [CRC header][parameter data]
    """
    crc = (zlib.crc32(param_data, 0) ^ 0xFFFFFFFF) & 0xFFFFFFFF
    return crc.to_bytes(4, byteorder='big') + param_data


def test_decode_simple_paramdb():
    """Test decoding the simple_paramdb.dat file."""
    dict_file = Path(__file__).parent / "resources" / "simple_dictionary.json"
    dat_file = Path(__file__).parent / "expected" / "simple_paramdb.dat"
    input_json_file = Path(__file__).parent / "input" / "simple_paramdb.json"

    # Load dictionary
    dict_parser = PrmJsonLoader(str(dict_file.resolve()))
    id_dict, name_dict, versions = dict_parser.construct_dicts(str(dict_file.resolve()))

    # Read and decode .dat file
    dat_bytes = dat_file.read_bytes()
    params = decode_dat_to_params(dat_bytes, id_dict)

    # Verify we got parameters
    assert len(params) > 0, "Should have decoded at least one parameter"

    # Convert to JSON and compare with original input
    decoded_json = params_to_json(params)
    expected_json = json.loads(input_json_file.read_text())

    assert decoded_json == expected_json, "Decoded JSON should match original input"


def test_round_trip_encode_decode():
    """Test that encoding then decoding produces the same result."""
    dict_file = Path(__file__).parent / "resources" / "simple_dictionary.json"
    input_json_file = Path(__file__).parent / "input" / "simple_paramdb.json"

    with tempfile.TemporaryDirectory() as temp_dir:
        # Encode JSON to .dat
        dat_file = Path(temp_dir) / "test.dat"
        convert_json(input_json_file, dict_file, dat_file, "dat")

        # Load dictionary
        dict_parser = PrmJsonLoader(str(dict_file.resolve()))
        id_dict, name_dict, versions = dict_parser.construct_dicts(str(dict_file.resolve()))

        # Decode .dat back to JSON
        dat_bytes = dat_file.read_bytes()
        params = decode_dat_to_params(dat_bytes, id_dict)
        decoded_json = params_to_json(params)

        # Compare with original
        expected_json = json.loads(input_json_file.read_text())
        assert decoded_json == expected_json, "Round-trip should produce identical JSON"


def test_params_to_text_format():
    """Test that params_to_text produces readable output."""
    dict_file = Path(__file__).parent / "resources" / "simple_dictionary.json"
    dat_file = Path(__file__).parent / "expected" / "simple_paramdb.dat"

    # Load dictionary
    dict_parser = PrmJsonLoader(str(dict_file.resolve()))
    id_dict, name_dict, versions = dict_parser.construct_dicts(str(dict_file.resolve()))

    # Decode parameters
    dat_bytes = dat_file.read_bytes()
    params = decode_dat_to_params(dat_bytes, id_dict)

    # Convert to text
    text_output = params_to_text(params)

    # Verify text contains expected elements
    assert "Component:" in text_output, "Text output should have component headers"
    assert "type:" in text_output, "Text output should include type information"
    assert "id:" in text_output, "Text output should include parameter IDs"
    assert len(text_output) > 0, "Text output should not be empty"


def test_params_to_csv_format():
    """Test that params_to_csv produces valid CSV output."""
    dict_file = Path(__file__).parent / "resources" / "simple_dictionary.json"
    dat_file = Path(__file__).parent / "expected" / "simple_paramdb.dat"

    # Load dictionary
    dict_parser = PrmJsonLoader(str(dict_file.resolve()))
    id_dict, name_dict, versions = dict_parser.construct_dicts(str(dict_file.resolve()))

    # Decode parameters
    dat_bytes = dat_file.read_bytes()
    params = decode_dat_to_params(dat_bytes, id_dict)

    # Convert to CSV
    csv_output = params_to_csv(params)

    # Verify CSV structure
    lines = csv_output.split("\n")
    assert len(lines) >= 2, "CSV should have header and at least one data row"
    assert lines[0] == "Component,Parameter,Value,Type,ID", "CSV should have correct header"

    # Check that data rows have the right number of columns
    for line in lines[1:]:
        if line:  # Skip empty lines
            # Count commas, accounting for quoted values
            # Simple check: should have at least 4 commas for 5 columns
            assert "," in line, "CSV data rows should have comma separators"


def test_decode_invalid_delimiter():
    """Test that decoding fails with invalid delimiter."""
    dict_file = Path(__file__).parent / "resources" / "simple_dictionary.json"

    # Load dictionary
    dict_parser = PrmJsonLoader(str(dict_file.resolve()))
    id_dict, name_dict, versions = dict_parser.construct_dicts(str(dict_file.resolve()))

    # Create invalid data with wrong delimiter (0xFF instead of 0xA5)
    param_data = b"\xFF\x00\x00\x00\x12\x00\x00\x11\x01test"

    # Add valid CRC so it passes CRC check but fails delimiter check
    invalid_data = add_crc_header(param_data)

    with pytest.raises(RuntimeError, match="Invalid delimiter"):
        decode_dat_to_params(invalid_data, id_dict)


def test_decode_unknown_param_id():
    """Test that decoding fails with unknown parameter ID."""
    dict_file = Path(__file__).parent / "resources" / "simple_dictionary.json"

    # Load dictionary
    dict_parser = PrmJsonLoader(str(dict_file.resolve()))
    id_dict, name_dict, versions = dict_parser.construct_dicts(str(dict_file.resolve()))

    # Create data with unknown parameter ID (0xFFFFFFFF)
    param_data = b"\xA5\x00\x00\x00\x08\xFF\xFF\xFF\xFF\x00\x00\x00\x00"
    invalid_data = add_crc_header(param_data)

    with pytest.raises(RuntimeError, match="Unknown parameter ID"):
        decode_dat_to_params(invalid_data, id_dict)


def test_decode_incomplete_data():
    """Test that decoding fails with incomplete data."""
    dict_file = Path(__file__).parent / "resources" / "simple_dictionary.json"

    # Load dictionary
    dict_parser = PrmJsonLoader(str(dict_file.resolve()))
    id_dict, name_dict, versions = dict_parser.construct_dicts(str(dict_file.resolve()))

    # Create incomplete data (delimiter and partial record size)
    param_data = b"\xA5\x00\x00"
    incomplete_data = add_crc_header(param_data)

    with pytest.raises(RuntimeError, match="Incomplete"):
        decode_dat_to_params(incomplete_data, id_dict)


def test_params_to_json_multiple_components():
    """Test that params_to_json handles multiple components correctly."""
    from fprime_gds.common.templates.prm_template import PrmTemplate
    from fprime_gds.common.models.serialize.numerical_types import U32Type

    # Create mock parameters from different components
    template1 = PrmTemplate(1, "param1", "comp1", U32Type, None)
    template2 = PrmTemplate(2, "param2", "comp1", U32Type, None)
    template3 = PrmTemplate(3, "param3", "comp2", U32Type, None)

    params = [
        (template1, 100),
        (template2, 200),
        (template3, 300),
    ]

    result = params_to_json(params)

    # Verify structure
    assert "comp1" in result, "Should have comp1"
    assert "comp2" in result, "Should have comp2"
    assert result["comp1"]["param1"] == 100
    assert result["comp1"]["param2"] == 200
    assert result["comp2"]["param3"] == 300


def test_decode_empty_file():
    """Test that decoding a file with only CRC header returns empty list."""
    dict_file = Path(__file__).parent / "resources" / "simple_dictionary.json"

    # Load dictionary
    dict_parser = PrmJsonLoader(str(dict_file.resolve()))
    id_dict, name_dict, versions = dict_parser.construct_dicts(str(dict_file.resolve()))

    # File with only CRC header (no parameter records)
    param_data = b""
    empty_data = add_crc_header(param_data)

    params = decode_dat_to_params(empty_data, id_dict)

    assert len(params) == 0, "File with only CRC header should decode to empty list"


def test_decode_file_too_small():
    """Test that decoding fails when file is smaller than CRC header."""
    dict_file = Path(__file__).parent / "resources" / "simple_dictionary.json"

    # Load dictionary
    dict_parser = PrmJsonLoader(str(dict_file.resolve()))
    id_dict, name_dict, versions = dict_parser.construct_dicts(str(dict_file.resolve()))

    # File too small to contain CRC header
    too_small_data = b"\x00\x00"

    with pytest.raises(RuntimeError, match="File too small"):
        decode_dat_to_params(too_small_data, id_dict)

def test_corrupted_crc_valid_data():
    """Test that decoding fails when CRC is corrupted but data format is correct."""
    dict_file = Path(__file__).parent / "resources" / "simple_dictionary.json"

    # Load dictionary
    dict_parser = PrmJsonLoader(str(dict_file.resolve()))
    id_dict, name_dict, versions = dict_parser.construct_dicts(str(dict_file.resolve()))

    # Create valid parameter data
    param_data = b"\xA5\x00\x00\x00\x08\x00\x00\x00\x01\x00\x00\x00\x64"  # param ID 1 with value 100
    valid_data = add_crc_header(param_data)

    # Corrupt the CRC by changing one byte in the header
    corrupted_data = bytes([valid_data[0] ^ 0xFF]) + valid_data[1:]

    with pytest.raises(RuntimeError, match="CRC mismatch"):
        decode_dat_to_params(corrupted_data, id_dict)

def test_encoder_format_conversion_array():
    """Test converting array to_jsonable format to encoder format."""
    from fprime_gds.common.templates.prm_template import PrmTemplate
    from fprime_gds.common.models.serialize.numerical_types import U32Type

    # Simulate array to_jsonable() output
    template = PrmTemplate(1, "arrayParam", "comp1", U32Type, None)
    array_value = {
        "name": "Array_U32_3",
        "type": "Array_U32_3",
        "size": 3,
        "values": [
            {"value": 10, "type": "U32"},
            {"value": 20, "type": "U32"},
            {"value": 30, "type": "U32"}
        ]
    }

    params = [(template, array_value)]
    result = params_to_json(params)

    # Should convert to simple list format
    assert result == {"comp1": {"arrayParam": [10, 20, 30]}}


def test_encoder_format_conversion_struct():
    """Test converting struct to_jsonable format to encoder format."""
    from fprime_gds.common.templates.prm_template import PrmTemplate
    from fprime_gds.common.models.serialize.numerical_types import U32Type

    # Simulate struct to_jsonable() output
    template = PrmTemplate(1, "structParam", "comp1", U32Type, None)
    struct_value = {
        "x": {"value": 1.0, "format": "{f}", "description": "X component"},
        "y": {"value": 2.0, "format": "{f}", "description": "Y component"},
        "z": {"value": 3.0, "format": "{f}", "description": "Z component"}
    }

    params = [(template, struct_value)]
    result = params_to_json(params)

    # Should convert to simple dict format
    assert result == {"comp1": {"structParam": {"x": 1.0, "y": 2.0, "z": 3.0}}}


def test_encoder_format_conversion_primitive():
    """Test converting primitive wrapper to encoder format."""
    from fprime_gds.common.templates.prm_template import PrmTemplate
    from fprime_gds.common.models.serialize.numerical_types import U32Type

    # Simulate primitive to_jsonable() output
    template = PrmTemplate(1, "intParam", "comp1", U32Type, None)
    primitive_value = {"value": 42, "type": "U32"}

    params = [(template, primitive_value)]
    result = params_to_json(params)

    # Should extract just the value
    assert result == {"comp1": {"intParam": 42}}


def test_encoder_format_conversion_passthrough():
    """Test that simple values pass through unchanged."""
    from fprime_gds.common.templates.prm_template import PrmTemplate
    from fprime_gds.common.models.serialize.numerical_types import U32Type

    # Simple values should pass through unchanged
    template1 = PrmTemplate(1, "numParam", "comp1", U32Type, None)
    template2 = PrmTemplate(2, "strParam", "comp1", U32Type, None)
    template3 = PrmTemplate(3, "listParam", "comp1", U32Type, None)

    params = [
        (template1, 123),
        (template2, "test"),
        (template3, [1, 2, 3])
    ]
    result = params_to_json(params)

    assert result == {
        "comp1": {
            "numParam": 123,
            "strParam": "test",
            "listParam": [1, 2, 3]
        }
    }


def test_encoder_format_nested_structures():
    """Test converting nested structures (array of structs)."""
    from fprime_gds.common.templates.prm_template import PrmTemplate
    from fprime_gds.common.models.serialize.numerical_types import U32Type

    # Array of structs
    template = PrmTemplate(1, "nestedParam", "comp1", U32Type, None)
    nested_value = {
        "name": "Array_Vector3_2",
        "type": "Array_Vector3_2",
        "size": 2,
        "values": [
            {
                "x": {"value": 1.0, "format": "{f}", "description": "X"},
                "y": {"value": 2.0, "format": "{f}", "description": "Y"},
                "z": {"value": 3.0, "format": "{f}", "description": "Z"}
            },
            {
                "x": {"value": 4.0, "format": "{f}", "description": "X"},
                "y": {"value": 5.0, "format": "{f}", "description": "Y"},
                "z": {"value": 6.0, "format": "{f}", "description": "Z"}
            }
        ]
    }

    params = [(template, nested_value)]
    result = params_to_json(params)

    # Should convert to nested simple format
    assert result == {
        "comp1": {
            "nestedParam": [
                {"x": 1.0, "y": 2.0, "z": 3.0},
                {"x": 4.0, "y": 5.0, "z": 6.0}
            ]
        }
    }


def test_decode_cli_uses_dictionary_size_store_type(tmp_path, monkeypatch):
    """fprime-prm-decode reads string length prefixes with the dictionary's FwSizeStoreType.

    The dictionary declares FwSizeStoreType as U64, so strings are prefixed with an 8-byte
    length. Decoding must not fall back to the U16 default.
    """
    dict_file = Path(__file__).parent / "resources" / "size_store_u64_dictionary.json"
    input_json_file = tmp_path / "params.json"
    input_json_file.write_text(json.dumps({"Demo.comp": {"NAME": "hello"}}))
    dat_file = tmp_path / "params.dat"
    decoded_file = tmp_path / "decoded.json"

    try:
        convert_json(input_json_file, dict_file, dat_file, "dat")
        # 4-byte CRC, 0xA5, 4-byte size, 4-byte ID, then the 8-byte length of "hello"
        assert dat_file.read_bytes()[13:21] == (5).to_bytes(8, "big")

        # Start the decode from the defaults, as a separate fprime-prm-decode process would
        globals_cleanup()
        monkeypatch.setattr(
            "sys.argv",
            ["fprime-prm-decode", str(dat_file), "-d", str(dict_file), "-f", "json", "-o", str(decoded_file)],
        )
        main_decode()

        assert json.loads(decoded_file.read_text()) == {"Demo.comp": {"NAME": "hello"}}
    finally:
        globals_cleanup()
