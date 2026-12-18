"""
files.py:

Module to encapsulate the handling of file uplink and downlink. This includes setting up and registering both the file
uplinker and the file downlinker. These will handle the transferring of file data to/from the host into the
communications layer.

@author mstarch
"""
from pathlib import Path
from typing import Type
import fprime_gds.common.files.downlinker
import fprime_gds.common.files.uplinker
from fprime_gds.plugin.definitions import gds_plugin_implementation, gds_plugin_specification


class Filing:
    """
    A composition object that holds references to a FileUplinker and file downlinker. This class implements the F Prime
    file protocol and is the base class of "file_transfer" plugins, which supply another uplinker and downlinker.
    """

    def __init__(self):
        """
        The filing composition consists of an uplinker and a downlinker
        """
        self.__uplinker = None
        self.__downlinker = None

    def setup_file_handling(
        self, down_store, file_encoder, file_decoder, distributor, log_dir, cooldown=0.5, chunk=256,
    ):
        """
        Sets up the file handling (uplink and downlink) from a pair of encoders and decoders.
        Raises a PermissionError if the down_store is not writable.

        :param down_store: downlink storage directory
        :param file_encoder: file encoder for uplink
        :param file_decoder: file decoder for downlink
        :param distributor: data distributor to register handshaking to
        :param log_dir: log directory to output downlink logs
        :param cooldown: cooldown period between uplink packets
        :param chunk: size of the data payload for a file uplink
        """
        self.__uplinker = fprime_gds.common.files.uplinker.FileUplinker(file_encoder, cooldown=cooldown, chunk=chunk)
        self.__downlinker = fprime_gds.common.files.downlinker.FileDownlinker(
            down_store, log_dir=log_dir
        )
        file_decoder.register(self.__downlinker)
        distributor.register("FW_PACKET_HAND", self.__uplinker)
        try:
            Path(down_store).mkdir(parents=True, exist_ok=True)
        except PermissionError:
            raise PermissionError(
                f"{down_store} is not writable. Fix permissions or change storage directory with --file-storage-directory."
            )

    @property
    def uplinker(self):
        """
        Property to return the uplinker

        :return: uplinker object
        """
        return self.__uplinker

    @property
    def downlinker(self):
        """
        Property to return the downlinker

        :return: downlinker object
        """
        return self.__downlinker

    @classmethod
    def get_name(cls):
        """Name of this plugin"""
        return "fprime"

    @classmethod
    @gds_plugin_implementation
    @gds_plugin_specification
    def register_file_transfer_plugin(cls) -> Type["Filing"]:
        """Register a plugin to provide file uplink and downlink

        Plugin hook for registering a plugin that supplies the file uplinker and downlinker of the standard pipeline,
        selected with `--file-transfer-selection`. Implementors of this hook must return a subclass of Filing that overrides
        `get_name`, `setup_file_handling`, and the `uplinker` and `downlinker` properties, which return objects with the
        interfaces of FileUplinker and FileDownlinker.

        Note: users should return the class, not an instance of the class. Needed arguments for instantiation are
        determined from class methods, solicited via the command line, and provided at construction time to the chosen
        instantiation.

        Returns:
            Filing subclass (not instance)
        """
        return cls
