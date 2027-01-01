"""
Tests for DataProductDecoder

Tests the decoding of F Prime Data Product binary files into JSON format:
- Basic decoding of various data types (primitives, arrays, structs)
- Header decoding and validation
- Record decoding for scalar and array types
- CRC validation during decoding
- Error handling for corrupted files

@Created on January 27, 2026
"""

from io import BytesIO
import pytest
import json
from pathlib import Path

from fprime_gds.common.dp.decoder import (
    DataProductDecoder,
    DataProductError,
    CRCError,
    RecordNotFoundError,
)
from fprime_gds.common.models.dictionaries import Dictionaries
from fprime_gds.common.models.serialize.string_type import StringType
from fprime_gds.common.templates.dp_record_template import DpRecordTemplate
from fprime_gds.common.utils.cleanup import globals_cleanup
from fprime_gds.common.utils.config_manager import ConfigManager


# Path to test data directory
TEST_DATA_DIR = Path(__file__).parent / "test_dp_data"
DICTIONARY_PATH = TEST_DATA_DIR / "dictionary.json"
DICTIONARY_REF_PATH = TEST_DATA_DIR / "dictionary_ref.json"


@pytest.fixture
def load_dictionary():
    """Fixture to load the test dictionary into ConfigManager before tests.
    Also uses the globals_cleanup utility to reset global state and not interfere 
    with other tests."""
    globals_cleanup()
    dictionaries = Dictionaries.load_dictionaries_into_config(str(DICTIONARY_PATH))
    yield dictionaries
    globals_cleanup()

@pytest.fixture
def load_dictionary_ref():
    """Fixture to load the test dictionary into ConfigManager before tests.
    Also uses the globals_cleanup utility to reset global state and not interfere 
    with other tests."""
    globals_cleanup()
    dictionaries = Dictionaries.load_dictionaries_into_config(str(DICTIONARY_REF_PATH))
    yield dictionaries
    globals_cleanup()


class TestDataProductDecoderBasicTypes:
    """Test decoding of basic primitive data types."""
    
    def test_decode_bool(self, load_dictionary, tmp_path):
        """Test decoding of boolean data product."""
        decoder = DataProductDecoder(
            load_dictionary,
            str(TEST_DATA_DIR / "makeBool.bin"),
            str(tmp_path / "makeBool.json")
        )
        result = decoder.decode()
        
        # Verify structure
        assert "Header" in result
        assert "Records" in result
        assert len(result["Records"]) > 0
        
        # Verify header has expected fields
        header = result["Header"]
        assert "Id" in header
        assert "DataSize" in header
        assert "Checksum" in header
    
    def test_decode_u32(self, load_dictionary, tmp_path):
        """Test decoding of U32 data product."""
        decoder = DataProductDecoder(
            load_dictionary,
            str(TEST_DATA_DIR / "makeU32.bin"),
            str(tmp_path / "makeU32.json")
        )
        result = decoder.decode()
        
        assert "Header" in result
        assert "Records" in result
        assert len(result["Records"]) > 0
    
    def test_decode_i8(self, load_dictionary, tmp_path):
        """Test decoding of I8 data product."""
        decoder = DataProductDecoder(
            load_dictionary,
            str(TEST_DATA_DIR / "makeI8.bin"),
            str(tmp_path / "makeI8.json")
        )
        result = decoder.decode()
        
        assert "Header" in result
        assert "Records" in result
    
    def test_decode_i16(self, load_dictionary, tmp_path):
        """Test decoding of I16 data product."""
        decoder = DataProductDecoder(
            load_dictionary,
            str(TEST_DATA_DIR / "makeI16.bin"),
            str(tmp_path / "makeI16.json")
        )
        result = decoder.decode()
        
        assert "Header" in result
        assert "Records" in result
    
    def test_decode_i32(self, load_dictionary, tmp_path):
        """Test decoding of I32 data product."""
        decoder = DataProductDecoder(
            load_dictionary,
            str(TEST_DATA_DIR / "makeI32.bin"),
            str(tmp_path / "makeI32.json")
        )
        result = decoder.decode()
        
        assert "Header" in result
        assert "Records" in result
    
    def test_decode_i64(self, load_dictionary, tmp_path):
        """Test decoding of I64 data product."""
        decoder = DataProductDecoder(
            load_dictionary,
            str(TEST_DATA_DIR / "makeI64.bin"),
            str(tmp_path / "makeI64.json")
        )
        result = decoder.decode()
        
        assert "Header" in result
        assert "Records" in result
    
    def test_decode_f32(self, load_dictionary, tmp_path):
        """Test decoding of F32 data product."""
        decoder = DataProductDecoder(
            load_dictionary,
            str(TEST_DATA_DIR / "makeF32.bin"),
            str(tmp_path / "makeF32.json")
        )
        result = decoder.decode()
        
        assert "Header" in result
        assert "Records" in result
    
    def test_decode_f64(self, load_dictionary, tmp_path):
        """Test decoding of F64 data product."""
        decoder = DataProductDecoder(
            load_dictionary,
            str(TEST_DATA_DIR / "makeF64.bin"),
            str(tmp_path / "makeF64.json")
        )
        result = decoder.decode()
        
        assert "Header" in result
        assert "Records" in result
    
    def test_decode_enum(self, load_dictionary, tmp_path):
        """Test decoding of enum data product."""
        decoder = DataProductDecoder(
            load_dictionary,
            str(TEST_DATA_DIR / "makeEnum.bin"),
            str(tmp_path / "makeEnum.json")
        )
        result = decoder.decode()
        
        assert "Header" in result
        assert "Records" in result


class TestDataProductDecoderArrayTypes:
    """Test decoding of array data types."""
    
    def test_decode_u8_array(self, load_dictionary, tmp_path):
        """Test decoding of U8 array data product."""
        decoder = DataProductDecoder(
            load_dictionary,
            str(TEST_DATA_DIR / "makeU8Array.bin"),
            str(tmp_path / "makeU8Array.json")
        )
        result = decoder.decode()
        
        assert "Header" in result
        assert "Records" in result
        assert len(result["Records"]) > 0
        
        # Array records should have a Size field
        record = result["Records"][0]
        assert "Data" in record
        assert "size" in record["Data"]
        assert isinstance(record["Data"]["values"], list)
    
    def test_decode_u32_array(self, load_dictionary, tmp_path):
        """Test decoding of U32 array data product."""
        decoder = DataProductDecoder(
            load_dictionary,
            str(TEST_DATA_DIR / "makeU32Array.bin"),
            str(tmp_path / "makeU32Array.json")
        )
        result = decoder.decode()
        
        assert "Header" in result
        assert "Records" in result
        record = result["Records"][0]
        assert "Data" in record
        assert "size" in record["Data"]
        assert isinstance(record["Data"]["values"], list)
    
    def test_decode_data_array(self, load_dictionary, tmp_path):
        """Test decoding of Data array data product."""
        decoder = DataProductDecoder(
            load_dictionary,
            str(TEST_DATA_DIR / "makeDataArray.bin"),
            str(tmp_path / "makeDataArray.json")
        )
        result = decoder.decode()
        
        assert "Header" in result
        assert "Records" in result
    
    def test_decode_fpp_array(self, load_dictionary, tmp_path):
        """Test decoding of FPP array data product."""
        decoder = DataProductDecoder(
            load_dictionary,
            str(TEST_DATA_DIR / "makeFppArray.bin"),
            str(tmp_path / "makeFppArray.json")
        )
        result = decoder.decode()
        
        assert "Header" in result
        assert "Records" in result


class TestDataProductDecoderComplexTypes:
    """Test decoding of complex/struct data types."""
    
    def test_decode_complex(self, load_dictionary, tmp_path):
        """Test decoding of complex struct data product."""
        decoder = DataProductDecoder(
            load_dictionary,
            str(TEST_DATA_DIR / "makeComplex.bin"),
            str(tmp_path / "makeComplex.json")
        )
        result = decoder.decode()
        
        assert "Header" in result
        assert "Records" in result
        assert len(result["Records"]) > 0


class TestDataProductDecoderProcessMethod:
    """Test the process() method that writes JSON output."""
    
    def test_process_writes_json_file(self, load_dictionary, tmp_path):
        """Test that process() writes a valid JSON file."""
        output_path = tmp_path / "output.json"
        decoder = DataProductDecoder(
            load_dictionary,
            str(TEST_DATA_DIR / "makeBool.bin"),
            str(output_path)
        )
        decoder.process()
        
        # Verify file was created
        assert output_path.exists()
        
        # Verify it's valid JSON
        with open(output_path, 'r') as f:
            data = json.load(f)
        
        assert "Header" in data
        assert "Records" in data
    
    def test_process_default_output_path(self, load_dictionary, tmp_path):
        """Test that process() uses default output path when not specified."""
        # Copy test file to tmp_path so we can test default naming
        import shutil
        test_bin = tmp_path / "test.bin"
        shutil.copy(TEST_DATA_DIR / "makeBool.bin", test_bin)
        
        decoder = DataProductDecoder(
            load_dictionary,
            str(test_bin)
        )
        decoder.process()
        
        # Default output should be test.json
        expected_output = tmp_path / "test.json"
        assert expected_output.exists()
        
        # Verify it's valid JSON
        with open(expected_output, 'r') as f:
            data = json.load(f)
        
        assert "Header" in data
        assert "Records" in data


class TestDataProductDecoderErrorHandling:
    """Test error handling and edge cases."""
    
    def test_decode_corrupted_file(self, load_dictionary, tmp_path):
        """Test decoding of corrupted data product file raises an error.
        
        Corrupted files may raise CRCError (if checksum fails) or 
        RecordNotFoundError (if record IDs are corrupted).
        """
        decoder = DataProductDecoder(
            load_dictionary,
            str(TEST_DATA_DIR / "CRC_FAILURE_EXPECTED.bin"),
            str(tmp_path / "corrupted.json")
        )
        
        # Corrupted file should raise some kind of error
        with pytest.raises((CRCError, RecordNotFoundError)):
            decoder.decode()

    def test_decode_corrupted_header(self, load_dictionary, tmp_path):
        """Test decoding of corrupted data product file raises an error.
        
        Corrupted files may raise CRCError (if checksum fails) or 
        RecordNotFoundError (if record IDs are corrupted).
        """
        decoder = DataProductDecoder(
            load_dictionary,
            str(TEST_DATA_DIR / "CRC_HEADER_FAILURE_EXPECTED.bin"),
            str(tmp_path / "corrupted.json")
        )

        # Corrupted file should raise some kind of error
        with pytest.raises((CRCError, RecordNotFoundError)):
            decoder.decode()

    def test_decode_nonexistent_file(self, load_dictionary, tmp_path):
        """Test decoding of non-existent file raises FileNotFoundError."""
        decoder = DataProductDecoder(
            load_dictionary,
            str(tmp_path / "nonexistent.bin"),
            str(tmp_path / "output.json")
        )
        
        with pytest.raises(FileNotFoundError):
            decoder.decode()
    
    def test_decode_file_too_small(self, load_dictionary, tmp_path):
        """Test decoding of file that is too small."""
        # Create a file that is smaller than minimum size
        small_file = tmp_path / "too_small.bin"
        small_file.write_bytes(b"x" * 10)
        
        decoder = DataProductDecoder(
            load_dictionary,
            str(small_file),
            str(tmp_path / "output.json")
        )
        
        # Should raise some exception (likely struct.error or similar)
        with pytest.raises(Exception):
            decoder.decode()


class TestDataProductDecoderRecordDecoding:
    """Test specific record decoding functionality."""
    
    def test_decode_header(self, load_dictionary):
        """Test header decoding returns expected fields."""
        decoder = DataProductDecoder(
            load_dictionary,
            str(TEST_DATA_DIR / "makeBool.bin")
        )
        
        with open(TEST_DATA_DIR / "makeBool.bin", 'rb') as f:
            header = decoder.decode_header(f)
            header_json = header.to_jsonable()
        
        # Verify all expected header fields are present
        expected_fields = ["PacketDescriptor", "Id", "Priority", "Time", 
                          "ProcTypes", "UserData", "DpState", "DataSize", "Checksum"]
        for field in expected_fields:
            assert field in header_json, f"Missing header field: {field}"
    
    def test_decode_scalar_record(self, load_dictionary):
        """Test decoding of scalar (non-array) record."""
        decoder = DataProductDecoder(
            load_dictionary,
            str(TEST_DATA_DIR / "makeU32.bin")
        )
        result = decoder.decode()
        
        # Find a scalar record (should not have Size field)
        records = result["Records"]
        assert len(records) > 0
        
        record = records[0]
        assert "Record" in record
        assert "Data" in record
    
    def test_decode_array_record(self, load_dictionary):
        """Test decoding of array record."""
        decoder = DataProductDecoder(
            load_dictionary,
            str(TEST_DATA_DIR / "makeU8Array.bin")
        )
        result = decoder.decode()
        
        # Array records should have Size and Data fields
        records = result["Records"]
        assert len(records) > 0
        
        record = records[0]
        assert "Data" in record
        assert "size" in record["Data"]
        assert isinstance(record["Data"]["values"], list)
        assert len(record["Data"]["values"]) == record["Data"]["size"]


class TestDataProductDecoderIntegration:
    """Integration tests for complete decoding workflow."""
    
    def test_decode_all_test_files(self, load_dictionary, tmp_path):
        """Test decoding of all valid test files."""
        valid_files = [
            "makeBool.bin",
            "makeComplex.bin",
            "makeDataArray.bin",
            "makeEnum.bin",
            "makeF32.bin",
            "makeF64.bin",
            "makeFppArray.bin",
            "makeI16.bin",
            "makeI32.bin",
            "makeI64.bin",
            "makeI8.bin",
            "makeU32.bin",
            "makeU32Array.bin",
            "makeU8Array.bin"
        ]
        
        for test_file in valid_files:
            file_path = TEST_DATA_DIR / test_file
            if file_path.exists():
                decoder = DataProductDecoder(
                    load_dictionary,
                    str(file_path),
                    str(tmp_path / f"{test_file}.json")
                )
                result = decoder.decode()
                
                # Basic validation
                assert "Header" in result, f"Failed to decode {test_file}: missing Header"
                assert "Records" in result, f"Failed to decode {test_file}: missing Records"
                assert len(result["Records"]) > 0, f"Failed to decode {test_file}: no records"
    
    def test_decode_and_verify_json_structure(self, load_dictionary, tmp_path):
        """Test that decoded JSON has consistent structure."""
        decoder = DataProductDecoder(
            load_dictionary,
            str(TEST_DATA_DIR / "makeComplex.bin"),
            str(tmp_path / "complex.json")
        )
        decoder.process()
        
        # Load and verify JSON structure
        with open(tmp_path / "complex.json", 'r') as f:
            data = json.load(f)
        
        # Verify top-level structure
        assert isinstance(data, dict)
        assert "Header" in data
        assert "Records" in data
        
        # Verify header structure
        assert isinstance(data["Header"], dict)
        
        # Verify records structure
        assert isinstance(data["Records"], list)
        for record in data["Records"]:
            assert isinstance(record, dict)
            assert "Record" in record
            assert "Data" in record

class TestDataProductDecoderCompressedProducts:
    """Test decoding of compressed products."""

    def test_decode_compressed(self, load_dictionary_ref, tmp_path):
        """Test that compressed records can be decoded"""
        decoder = DataProductDecoder(
            load_dictionary_ref,
            str(TEST_DATA_DIR / "DpDemoCompressed.fdp")
        )
        result = decoder.decode()

        # Should contain 14 records from DpDemo
        records = result["Records"]
        assert len(records) == 14

    def test_decode_compressed_raw(self, load_dictionary_ref, tmp_path):
        """Test that RAW compressed records can be generated"""
        decoder = DataProductDecoder(
            load_dictionary_ref,
            str(TEST_DATA_DIR / "DpDemoCompressed.fdp"),
            disable_decompression=True
        )
        result = decoder.decode()

        # Product should contain one compressed record segment
        records = result["Records"]
        assert len(records) == 1
        assert result["Records"][0]["Record"]["record_name"] == "DpCompression.dpCompressProc.CompressionRecord"

    def test_decode_compressed_compare(self, load_dictionary_ref, tmp_path):
        """Test that compressed records can be identical to uncompressed records"""
        decoder_compressed = DataProductDecoder(
            load_dictionary_ref,
            str(TEST_DATA_DIR / "DpDemoCompressed.fdp")
        )
        result_compressed = decoder_compressed.decode()

        decoder_uncompressed = DataProductDecoder(
            load_dictionary_ref,
            str(TEST_DATA_DIR / "DpDemoUncompressed.fdp")
        )
        result_uncompressed = decoder_uncompressed.decode()

        assert result_uncompressed["Records"] == result_compressed["Records"]


class TestDataProductDecoderArrayBounds:
    """Test bounds checking on array-record decoding against DataSize and stream budgets."""

    def test_oversized_array_size_raises_data_product_error(self, load_dictionary, tmp_path):
        """Patched array_size exceeding remaining DataSize must raise DataProductError
        without issuing an unbounded read()."""
        orig_bytes = bytearray((TEST_DATA_DIR / "makeU32Array.bin").read_bytes())

        with open(TEST_DATA_DIR / "makeU32Array.bin", "rb") as f:
            probe = DataProductDecoder(load_dictionary, str(TEST_DATA_DIR / "makeU32Array.bin"))
            probe.decode_header(f)
            pos_after_header = f.tell()

        id_size = ConfigManager().get_type("FwDpIdType").getSize()
        array_size_offset = pos_after_header + id_size
        orig_bytes[array_size_offset : array_size_offset + 2] = b"\xff\xff"

        malformed_path = tmp_path / "oversized_u32_array.bin"
        malformed_path.write_bytes(orig_bytes)

        decoder = DataProductDecoder(
            load_dictionary,
            str(malformed_path),
            str(tmp_path / "oversized_u32_array.json"),
        )
        with pytest.raises(DataProductError, match="declares 65535 elements"):
            decoder.decode()

        # process() should catch DataProductError cleanly and return False
        assert decoder.process() is False

    def test_decode_record_direct_call_bounds_against_stream(self, load_dictionary):
        """Direct decode_record() call without remaining_bytes still rejects oversized array_size."""
        # Find the U32 array record ID from the loaded dictionary
        u32_array_id = next(
            rid
            for rid, tpl in load_dictionary.dp_record_id.items()
            if tpl.get_is_array() and tpl.get_type().getMaxSize() == 4
        )
        # Declare 500 U32 elements (2000 bytes) in a stream with only 8 payload bytes
        stream = BytesIO(b"\x01\xf4" + b"\x00" * 8)
        decoder = DataProductDecoder(load_dictionary, "dummy.bin")
        with pytest.raises(DataProductError, match="only 8 bytes remain"):
            decoder.decode_record(stream, u32_array_id)

    def test_truncated_array_size_field_raises_data_product_error(self, load_dictionary):
        """Array record with fewer remaining bytes than FwSizeStoreType raises DataProductError."""
        u32_array_id = next(
            rid for rid, tpl in load_dictionary.dp_record_id.items() if tpl.get_is_array()
        )
        stream = BytesIO(b"\x01")
        decoder = DataProductDecoder(load_dictionary, "dummy.bin")
        with pytest.raises(DataProductError, match="array size"):
            decoder.decode_record(stream, u32_array_id, remaining_bytes=1)

    def test_variable_length_string_array_valid_and_clamped(self, load_dictionary):
        """Valid array of short strings succeeds even when array_size * getMaxSize() > remaining_bytes,
        and read() is clamped to remaining_bytes."""
        ShortStr = StringType.construct_type("ShortStr", max_length=256)
        record_id = 99999
        load_dictionary.dp_record_id[record_id] = DpRecordTemplate(
            record_id=record_id,
            record_name="Test.StringArrayRecord",
            record_type=ShortStr,
            is_array=True,
        )

        # 3 short strings ("a", "bb", "ccc") -> total payload = (2+1)+(2+2)+(2+3) = 12 bytes
        # Whereas 3 * getMaxSize() = 3 * 258 = 774 bytes >> 12 bytes
        payload = b"".join(ShortStr(s).serialize() for s in ["a", "bb", "ccc"])
        array_size_bytes = ConfigManager().get_type("FwSizeStoreType")(3).serialize()
        trailing_bytes = b"\xde\xad\xbe\xef"  # simulates CRC bytes after DataSize

        class TrackingBytesIO(BytesIO):
            def __init__(self, data):
                super().__init__(data)
                self.read_sizes = []

            def read(self, size=-1):
                self.read_sizes.append(size)
                return super().read(size)

        stream = TrackingBytesIO(array_size_bytes + payload + trailing_bytes)
        decoder = DataProductDecoder(load_dictionary, "dummy.bin")
        rec = decoder.decode_record(
            stream, record_id, remaining_bytes=len(array_size_bytes) + len(payload)
        )

        assert rec["Data"]["values"] == ["a", "bb", "ccc"]
        # Read must have been clamped to payload size (12), never 774
        assert max(stream.read_sizes) <= len(payload)
        # Stream should stop right before trailing CRC bytes
        assert stream.read() == trailing_bytes

    def test_variable_length_string_array_impossible_count_rejected(self, load_dictionary):
        """String array whose minimum possible size exceeds remaining_bytes is rejected cleanly."""
        ShortStr = StringType.construct_type("ShortStr2", max_length=256)
        record_id = 99998
        load_dictionary.dp_record_id[record_id] = DpRecordTemplate(
            record_id=record_id,
            record_name="Test.StringArrayRecord2",
            record_type=ShortStr,
            is_array=True,
        )
        # Declare 20 strings (min 40 bytes for 2-byte length prefixes) with only 10 bytes remaining
        array_size_bytes = ConfigManager().get_type("FwSizeStoreType")(20).serialize()
        stream = BytesIO(array_size_bytes + b"\x00" * 10)
        decoder = DataProductDecoder(load_dictionary, "dummy.bin")
        with pytest.raises(DataProductError, match="declares 20 elements"):
            decoder.decode_record(stream, record_id, remaining_bytes=len(array_size_bytes) + 10)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
