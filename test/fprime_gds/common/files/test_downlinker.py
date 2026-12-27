"""Tests for FileDownlinker error handling and state recovery."""

from unittest.mock import patch

from fprime_gds.common.data_types.file_data import (
    EndPacketData,
    StartPacketData,
    DataPacketData,
)
from fprime_gds.common.files.downlinker import FileDownlinker, FileStates


def _send_file(downlinker, seq, source, dest, payload=b"hello"):
    """Helper to send START, DATA, and END packets for a single file."""
    downlinker.data_callback(StartPacketData(seq, len(payload), source, dest))
    downlinker.data_callback(DataPacketData(seq, 0, payload))
    downlinker.data_callback(EndPacketData(seq, 0))


def test_downlinker_recovers_after_directory_dest(tmp_path):
    """Invalid directory destination (e.g. b'.') must not stick self.active."""
    downlinker = FileDownlinker(directory=str(tmp_path))

    _send_file(downlinker, 1, b"src_bad", b".")
    assert downlinker.state == FileStates.IDLE
    assert downlinker.active is None

    _send_file(downlinker, 2, b"src_good", b"after1.bin", b"ok")
    assert downlinker.state == FileStates.IDLE
    assert downlinker.active is None
    assert (tmp_path / "after1.bin").read_bytes() == b"ok"


def test_downlinker_recovers_after_oserror_on_open(tmp_path):
    """Any OSError during open() must reset self.active to None."""
    downlinker = FileDownlinker(directory=str(tmp_path))

    with patch(
        "fprime_gds.common.files.helpers.TransmitFile.open",
        side_effect=OSError("Simulated OS error"),
    ):
        downlinker.data_callback(StartPacketData(1, 5, b"src_err", b"bad.bin"))

    assert downlinker.state == FileStates.ERROR
    assert downlinker.active is None

    _send_file(downlinker, 2, b"src_good", b"after2.bin", b"recovered")
    assert downlinker.state == FileStates.IDLE
    assert downlinker.active is None
    assert (tmp_path / "after2.bin").read_bytes() == b"recovered"
