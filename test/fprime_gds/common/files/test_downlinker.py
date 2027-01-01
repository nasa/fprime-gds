"""Tests for FileDownlinker error handling and state recovery."""

import logging
from unittest.mock import patch

from fprime_gds.common.data_types.file_data import (
    EndPacketData,
    StartPacketData,
    DataPacketData,
)
from fprime_gds.common.files.downlinker import FileDownlinker, FileStates


def _send_file(downlinker, source, dest, payload=b"hello"):
    """Helper to send START, DATA, and END packets with seqIDs 0, 1, and 2."""
    downlinker.data_callback(StartPacketData(0, len(payload), source, dest))
    downlinker.data_callback(DataPacketData(1, 0, payload))
    downlinker.data_callback(EndPacketData(2, 0))


def test_downlinker_recovers_after_directory_dest(tmp_path, caplog):
    """Invalid directory destination (e.g. b".") must enter ERROR and keep self.active None."""
    downlinker = FileDownlinker(directory=str(tmp_path))

    with caplog.at_level(logging.WARNING, logger="downlink"):
        downlinker.data_callback(StartPacketData(0, 5, b"src_bad", b"."))
        assert downlinker.state == FileStates.ERROR
        assert downlinker.active is None
        assert "Destination path is a directory" in caplog.text

        downlinker.data_callback(DataPacketData(1, 0, b"hello"))
        downlinker.data_callback(EndPacketData(2, 0))
        assert downlinker.state == FileStates.IDLE
        assert downlinker.active is None

        caplog.clear()
        _send_file(downlinker, b"src_good", b"after1.bin", b"ok")

    assert downlinker.state == FileStates.IDLE
    assert downlinker.active is None
    assert (tmp_path / "after1.bin").read_bytes() == b"ok"
    assert "unexpected sequence id" not in caplog.text


def test_downlinker_recovers_after_oserror_on_open(tmp_path, caplog):
    """Any OSError during open() must reset self.active to None."""
    downlinker = FileDownlinker(directory=str(tmp_path))

    with caplog.at_level(logging.WARNING, logger="downlink"):
        with patch(
            "fprime_gds.common.files.helpers.TransmitFile.open",
            side_effect=OSError("Simulated OS error"),
        ):
            downlinker.data_callback(StartPacketData(0, 5, b"src_err", b"bad.bin"))

        assert downlinker.state == FileStates.ERROR
        assert downlinker.active is None

        caplog.clear()
        _send_file(downlinker, b"src_good", b"after2.bin", b"recovered")

    assert downlinker.state == FileStates.IDLE
    assert downlinker.active is None
    assert (tmp_path / "after2.bin").read_bytes() == b"recovered"
    assert "unexpected sequence id" not in caplog.text


def test_downlinker_recovers_after_nul_byte_dest(tmp_path, caplog):
    """A destPath containing a NUL byte raises ValueError and must not strand self.active."""
    downlinker = FileDownlinker(directory=str(tmp_path))

    with caplog.at_level(logging.WARNING, logger="downlink"):
        downlinker.data_callback(StartPacketData(0, 5, b"src_nul", b"a\x00b"))
        assert downlinker.state == FileStates.ERROR
        assert downlinker.active is None

        caplog.clear()
        _send_file(downlinker, b"src_good", b"after3.bin", b"nul_ok")

    assert downlinker.state == FileStates.IDLE
    assert downlinker.active is None
    assert (tmp_path / "after3.bin").read_bytes() == b"nul_ok"
    assert "unexpected sequence id" not in caplog.text
