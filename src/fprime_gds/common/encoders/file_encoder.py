"""
@brief Encoder for file data

This encoder takes in file objects, serializes them, and sends the results
to all registered senders. Already encoded bytes (other file protocols) are
sent as the data of the same packet, without serialization.

Serialized command format:
    +--------------------------------+          -
    | Header = "A5A5 "               |          |
    | (5 byte string)                |          |
    +--------------------------------+      Added by
    | Destination = "GUI " or "FSW " |       Sender
    | (4 byte string)                |          |
    +--------------------------------+          -
    | Command descriptor             |
    | (0x????????)                   |
    | (4 byte number)                |
    +--------------------------------+
    | Length of descriptor, opcode,  |
    | and argument data              |
    | (4 bytes)                      |
    +--------------------------------+
    | Packet type                    |
    | (4 bytes)                      |
    +--------------------------------+
    | Sequence ID                    |
    | (4 bytes)                      |
    +--------------------------------+
    | Type specific                  |
    +--------------------------------+
    | Type specific                  |
    +--------------------------------+
    | ...                            |
    +--------------------------------+
    | Type specific                  |
    +--------------------------------+

@date Created February 2020-02-05
@author mstarch

@bug No known bugs
"""

import struct

from fprime_gds.common.models.serialize.numerical_types import U32Type
from fprime_gds.constants import DATA_ENCODING

from fprime_gds.common.data_types.file_data import (
    CancelPacketData,
    DataPacketData,
    EndPacketData,
    FilePacketType,
    StartPacketData,
)
from fprime_gds.common.utils.config_manager import ConfigManager

from . import encoder


# Packets of the F Prime file protocol
FilePacket = StartPacketData | DataPacketData | EndPacketData | CancelPacketData


class FileEncoder(encoder.Encoder):
    """
    Encodes the file data. This plugs into the uplink system and allows for data to be sent to the spacecraft.
    """

    def __init__(self):
        """
        Constructs a file encoder. Defaults to FSW as destination.
        """
        super().__init__()

    def encode_api(self, data: FilePacket | bytes | bytearray | memoryview) -> bytes:
        """
        Encodes file data and adds the file packet framing. This will allow the data to be sent out.

        :param data: FilePacket type to send, or already encoded bytes (e.g. a CFDP PDU) to frame as-is.
        :return: encoded bytes data
        """
        if isinstance(data, (bytes, bytearray, memoryview)):
            # Raw bytes (e.g. a CFDP PDU) are already encoded and only need the file packet framing
            out_data = bytes(data)
        else:
            out_data = self.encode_file_packet(data)
        descriptor_obj = ConfigManager().get_type("ComCfg.Apid")("FW_PACKET_FILE")
        length_obj = ConfigManager().get_config("msg_len")()
        length_obj.val = descriptor_obj.getSize() + len(out_data)
        header = (
            U32Type(0x5A5A5A5A).serialize()
            + length_obj.serialize()
            + descriptor_obj.serialize()
        )
        return header + out_data

    @staticmethod
    def encode_file_packet(data: FilePacket) -> bytes:
        """Encodes a packet of the F Prime file protocol, without framing"""
        out_data = struct.pack(">BI", int(data.packetType.value), data.seqID)
        # Packet Type determines the variables following the seqID
        if data.packetType == FilePacketType.START:
            file_src_enc = data.sourcePath.encode(DATA_ENCODING)
            file_dst_enc = data.destPath.encode(DATA_ENCODING)
            out_data += struct.pack(">IB", data.size, len(file_src_enc))
            out_data += file_src_enc
            out_data += struct.pack(">B", len(file_dst_enc))
            out_data += file_dst_enc
        elif data.packetType == FilePacketType.DATA:
            out_data += struct.pack(">IH", data.offset, data.length)
            out_data += data.dataVar
        elif data.packetType == FilePacketType.END:
            out_data += struct.pack(">I", data.hashValue)
        elif data.packetType != FilePacketType.CANCEL:
            msg = f"Invalid packet type found while encoding: {data.packetType}"
            raise Exception(msg)
        return out_data
