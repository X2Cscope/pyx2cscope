"""X2CScope module for interfacing with the X2C firmware enabled embedded systems.

The pyx2cscope Python package communicates with X2Cscope enabled firmwares running on Microchip microcontrollers. It
is utilising LNET protocol to communicate with the firmware. LNET protocol is implemented in the mchplnet package.
The package provides an interface to connect to the firmware, set up scope channels, request data, and a process
received data.
"""

import logging
from dataclasses import dataclass
from numbers import Number
from typing import Dict, List, Optional

from mchplnet.errors import ServiceResult
from mchplnet.interfaces.abstract_interface import Interface
from mchplnet.interfaces.factory import InterfaceFactory, InterfaceType
from mchplnet.lnet import SCOPE_STATE_IDLE, LNet
from mchplnet.services.frame_load_parameter import LoadScopeData
from mchplnet.services.frame_stream_control import RING_WHOLE_ARRAY
from mchplnet.services.scope import ScopeChannel, ScopeSetup, ScopeTrigger
from pyx2cscope.stream import ScopeStream, StreamChannel, StreamData
from pyx2cscope.variable.variable import Variable, VariableInfo
from pyx2cscope.variable.variable_factory import FileType, VariableFactory

# Configure logging for debugging and tracking
logging.basicConfig(
    level=logging.ERROR,
    filename=__name__ + ".log",
)

# Define constants for magic values
UC_WIDTH_16BIT = 2
UC_WIDTH_32BIT = 4
MAX_STREAM_CHANNELS = 8


def get_variable_as_scope_channel(variable: Variable) -> ScopeChannel:
    """Converts a Variable object to a ScopeChannel object.

    Args:
        variable (Variable): The variable to be converted to a ScopeChannel.

    Returns:
        ScopeChannel: A ScopeChannel object representing the given variable.
    """
    return ScopeChannel(
        name=variable.info.name,
        source_location=variable.info.address,
        data_type_size=variable.get_width(),
        source_type=0,
        is_integer=variable.is_integer(),
        is_signed=variable.is_signed(),
    )


@dataclass
class TriggerConfig:
    """Configuration class for scope trigger settings.

    Attributes:
        variable (Variable): The variable to use as the trigger source.
        trigger_level (int): The trigger level value for a specified channel.
        trigger_mode (int): 0 Auto, 1 Triggered (default) .
        trigger_delay (int): Number of samples, > 0 pre-trigger, < 0 post-trigger (default 0).
        trigger_edge (int): Falling edge 0, rising edge 1.
    """

    variable: Variable
    trigger_level: float = 0
    trigger_mode: int = 1
    trigger_delay: int = 0
    trigger_edge: int = 0


class X2CScope:
    """X2CScope class for interfacing with the X2C Scope tool.

    This class provides methods for connecting to the scope, setting up scope channels,
    requesting data, and processing received data.

    Attributes:
        interface (Interface): Interface object for communication.
        lnet (LNet): LNet object for low-level network operations.
        variable_factory (VariableFactory): Factory to create Variable objects.
        scope_setup: Configuration for the scope setup.
        convert_list (dict): Dictionary to store variable conversion functions.
        uc_width (int): the processor architecture 2: 16 bit, 4: 32 bit.
    """

    def __init__(self, elf_file: str = None, interface: InterfaceType = None, **kwargs):
        """Initialize the X2CScope instance.

        Args:
            elf_file (str): Path to the ELF file.
            interface (Interface): Communication interface to be used, defaults to None.
            **kwargs: Key defined arguments.
        """
        self.interface = InterfaceFactory.get_interface(interface, **kwargs)
        self.lnet = LNet(self.interface)
        self.variable_factory = VariableFactory(self.lnet, elf_file)
        self.scope_setup = self.lnet.get_scope_setup()
        self.convert_list = {}
        self.uc_width = self.variable_factory.device_info.uc_width
        self._stream: Optional[ScopeStream] = None

    def set_interface(self, interface: Interface):
        """Set the communication interface for the scope.

        Args:
            interface (Interface): The interface to be set for communication.
        """
        self.interface = interface
        self.lnet = LNet(interface)
        self.scope_setup = self.lnet.get_scope_setup()
        self.variable_factory.set_lnet_interface(self.lnet)

    def connect(self):
        """Establish a connection with the scope interface."""
        self.interface.start()

    def disconnect(self):
        """Terminate the connection with the scope interface (a running stream is stopped first)."""
        self.stop_stream()
        self.interface.stop()

    def list_variables(self) -> List[str]:
        """List all available variables.

        Returns:
            List[str]: A list of available variable names.
        """
        return self.variable_factory.get_var_list()

    def list_sfr(self) -> List[str]:
        """List all available SFR (Special Function Register) names.

        Returns:
            List[str]: A list of SFR names.
        """
        return self.variable_factory.get_sfr_list()

    def get_variable(self, name: str, sfr: bool = False) -> Variable:
        """Retrieve a variable by its name.

        Args:
            name (str): The name of the variable to retrieve.
            sfr (bool): Whether to retrieve a peripheral register (SFR) or a firmware variable.

        Returns:
            Variable: The requested variable object.
        """
        return self.variable_factory.get_variable(name, sfr=sfr)

    def get_variable_raw(self, variable_info: VariableInfo) -> Variable:
        """Retrieve a variable by its definition encapsulated by VariableInfo Dataclass.

        Args:
            variable_info (VariableInfo): The information of the variable.

        Returns:
            Variable: The requested variable object.
        """
        return self.variable_factory.get_variable_raw(variable_info)

    def export_variables(self, filename: Optional[str] = None, ext: FileType = FileType.YAML, items=None):
        """Store the variables registered on the elf file to a pickle file.

        Args:
            filename (str): The path and name of the file to store data to. Defaults to 'elf_file_name.yml'.
            ext (FileType): The file extension type to be used (elf, yml, pkl, etc.)
            items (List): A list of variable names or variables to export. Export all variables if empty.
        """
        self.variable_factory.export_variables(filename, ext, items)

    def import_variables(self, filename: str):
        """Import and load variables registered on the file.

        Currently supported files are Elf (.elf), Pickle (.pkl), and Yaml (.yml).
        This method clears any loaded variable.

        Args:
            filename (str): The name of the file and its path.
        """
        self.variable_factory.import_variables(filename)

    def check_compatibility(self) -> dict:
        """Check whether the currently loaded ELF appears compatible with the connected target."""
        return self.variable_factory.check_device_compatibility()

    def add_scope_channel(self, variable: Variable, trigger: bool = False) -> int:
        """Add a variable as a scope channel.

        Args:
            variable (Variable): The variable to be added as a scope channel.
            trigger (bool, optional): If set to True, the channel will be used as a trigger. Defaults to False.

        Returns:
            int: The ID of the added scope channel.
        """
        scope_channel = get_variable_as_scope_channel(variable)
        self.convert_list[variable.info.name] = variable.bytes_to_value
        return self.scope_setup.add_channel(scope_channel, trigger)

    def clear_all_scope_channel(self):
        """Remove all variables from the scope channel and reset any trigger.

        Returns:
            None.
        """
        variables = set(
            self.convert_list.keys()
        )  # make a copy so we may delete inside the loop
        for variable in variables:
            self.convert_list.pop(variable)
            self.scope_setup.remove_channel(variable)

    def remove_scope_channel(self, variable: Variable):
        """Remove a variable from the scope channel.

        Args:
            variable (Variable): The variable to be removed from the scope channel.

        Returns:
            The result of the channel removal operation.
        """
        if variable.info.name in self.convert_list:
            self.convert_list.pop(variable.info.name)
        return self.scope_setup.remove_channel(variable.info.name)

    def get_scope_channel_list(self) -> Dict[str, ScopeChannel]:
        """Get a list of all scope channels.

        Returns:
            Dict[str, ScopeChannel]: A dictionary of scope channels with their names as keys.
        """
        return self.scope_setup.list_channels()

    def reset_scope_trigger(self):
        """Resets scope trigger settings, i.e., no triggering will happen."""
        self.scope_setup.reset_trigger()

    def set_scope_trigger(self, config: TriggerConfig):
        """Set the scope trigger configuration.

        Args:
            config (TriggerConfig): Configuration object for trigger settings.
        """
        scope_trigger = ScopeTrigger(
            channel=get_variable_as_scope_channel(config.variable),
            trigger_level=config.trigger_level,
            trigger_delay=config.trigger_delay,
            trigger_edge=config.trigger_edge,
            trigger_mode=config.trigger_mode,
        )
        # check if trigger level is within variable range
        min_value, max_value = config.variable._get_min_max_values()
        if min_value > config.trigger_level or max_value < config.trigger_level:
            scope_trigger.trigger_level = min_value if min_value > config.trigger_level else max_value
        self.scope_setup.set_trigger(scope_trigger)

    def clear_trigger(self):
        """Reset the trigger configuration."""
        self.scope_setup.reset_trigger()

    def set_sample_time(self, sample_time: int):
        """Define the resolution how the samples will be buffered at the internal buffer.

        This can be used to extend total sampling time at the cost of resolution.
        In the pyX2Cscope API, values start at 1, while LNET uses a 0-based pre-scaler.
        1 = every sample, 2 = every 2nd sample, 3 = every 3rd sample ...

        Args:
            sample_time (int): The sample time factor.
        """
        sample_time = 1 if sample_time < 1 else sample_time
        self.scope_setup.set_sample_time_factor(sample_time - 1)

    def set_scope_state(self, scope_state: int):
        """Set the state of the scope.

        Args:
            scope_state (int): The desired scope state.
        """
        self.scope_setup.set_scope_state(scope_state)

    def request_scope_data(self):
        """Request scope data from the LNet layer.

        Calling this method will start the scope sampling at the microcontroller side.
        This function should be called once all the required settings are made for data acquisition.

        Raises:
            RuntimeError: While a stream runs (the scope either captures or streams; stop it first).
        """
        if self.is_streaming():
            raise RuntimeError("the scope is streaming: stop the stream (stop_stream()) before a capture")
        self.lnet.save_parameter()

    def is_scope_data_ready(self) -> bool:
        """Check if the sampling of scope data is ready.

        Before calling this method, call request_scope_data() first.
        Please insert a delay between is_scope_data_ready().

        The capture is complete only when the target reports an idle scope (scope_state == 0).
        The data array pointer is not a completion criterion: in triggered mode the target writes
        a ring buffer, so the pointer reaches the end of the used length on every pass, also
        while the post-trigger samples are still being written (see issue #141).

        Returns:
            bool: True if the scope data is ready, False otherwise.
        """
        scope_data = self.lnet.load_parameters()
        return scope_data.scope_state == 0

    def get_trigger_position(self) -> int:
        """Get the position of the trigger event.

        Returns:
            int: The index position of the trigger event.
        """
        scope_data: LoadScopeData = self.lnet.scope_data
        return int(
            scope_data.trigger_event_position
            / self.scope_setup.get_dataset_size()
        )

    def get_delay_trigger_position(self) -> int:
        """Get the position of the delay trigger.

        Returns:
            int: The index position of the delay trigger.
        """
        trigger_position = self.get_trigger_position()
        return int(trigger_position - self.scope_setup.scope_trigger.trigger_delay)

    def _calc_sda_used_length(self) -> int:
        """Calculate the used length of the Scope Data Array (SDA).

        Returns:
            int: The length of the used portion of the SDA.
        """
        bytes_not_used = self.lnet.scope_data.data_array_size % (
            self.scope_setup.get_dataset_size() / self.uc_width
        )
        return self.lnet.scope_data.data_array_size - bytes_not_used

    def _read_array_chunks(self) -> List[bytearray]:
        """Read array chunks from the LNet layer.

        Returns:
            List[bytearray]: A list containing the chunk data.
        """
        chunk_data = []
        data_type = 1  # It will always be 1 for array data
        chunk_size = 253  # Full chunk excluding Service-ID and Error-ID, total bytes 255 (0xFF)
        num_chunks = self._calc_sda_used_length() // chunk_size
        chunk_rest = self._calc_sda_used_length() % chunk_size
        loop = num_chunks if chunk_rest == 0 else num_chunks + 1
        for i in range(int(loop)):
            current_address = self.lnet.scope_data.data_array_address + i * chunk_size
            data_size = chunk_size if i < int(num_chunks) else int(chunk_rest)
            try:
                # Read the chunk of data
                data = self.lnet.get_ram_array(current_address, data_size, data_type)
                chunk_data.extend(data)
            except Exception as e:
                logging.error(f"Error reading chunk {i}: {str(e)}")

        return chunk_data

    def read_array(self, data_type: int) -> List[bytearray]:
        """Read an array from the specified address in the MCU memory.

        Args:
            data_type (int): The type of data to read.

        Returns:
            List[bytearray]: The read data.
        """
        chunk_data = []
        chunk_size = (
            253  # Full chunk excluding CRC and Service-ID, total bytes 255 (0xFF)
        )
        for i in range(5):
            current_address = self.lnet.scope_data.data_array_address + i * chunk_size
            try:
                data = self.lnet.get_ram_array(current_address, chunk_size, data_type)
                chunk_data.extend(data)
            except Exception as e:
                logging.error(f"Error reading chunk {i}: {str(e)}")
        return chunk_data

    def _sort_channel_data(self, data: bytearray) -> Dict[str, List[Number]]:
        """Sort and convert the dataset byte order into channel byte order.

        Args:
            data (bytearray): The raw data read from the scope.

        Returns:
            Dict[str, List[Number]]: A dictionary with channel names as keys and lists of sorted data as values.
        """
        channels = {channel: [] for channel in self.scope_setup.list_channels()}
        dataset_size = self.scope_setup.get_dataset_size()

        for i in range(0, len(data), dataset_size):
            dataset = data[i : i + dataset_size]
            if len(dataset) != dataset_size:
                continue  # Skip this dataset if it's not the complete expected size

            j = 0
            for name, channel in self.scope_setup.list_channels().items():
                k = channel.data_type_size + j
                if k > len(dataset):  # Ensure the data chunk is complete
                    break
                value = self.convert_list[name](dataset[j:k])
                channels[name].append(value)
                j = k
        return channels

    def _filter_channels(
        self, channels: Dict[str, List[Number]]
    ) -> Dict[str, List[Number]]:
        """Filter the channels to include only valid data.

        Args:
            channels (Dict[str, List[Number]]): The dictionary of channels with raw data.

        Returns:
            Dict[str, List[Number]]: The filtered dictionary of channels with valid data only.
        """
        # there is no need to rearrange the byte vector
        if self.scope_setup.scope_trigger.trigger_delay < 0:
            return channels

        start = self.get_delay_trigger_position()
        for channel in channels:
            rest = channels[channel][0:start]
            channels[channel] = channels[channel][start:]
            channels[channel].extend(rest)
        return channels

    def get_scope_channel_data(self, valid_data: bool = True) -> Dict[str, List[Number]]:
        """Get the sorted and optionally filtered scope channel data.

        Args:
            valid_data (bool, optional): If True, return only valid data. Defaults to True.

        Returns:
            Dict[str, List[Number]]: A dictionary with channel names as keys and data lists as values.
        """
        # handle only if there is at least one channel added to the scope
        if self.scope_setup.channels:
            data = self._read_array_chunks()
            channels = self._sort_channel_data(data)
            return self._filter_channels(channels) if valid_data else channels
        return {}

    def get_scope_sample_time(self, time: float) -> float:
        """Evaluate the scope sample time based on user-provided time value.

        X2Cscope has an internal buffer which is filled with data at a specific rate.
        The argument time relates to the sampling rate of each sample. The total scope
        channel time depends on the size of the internal buffer, the sampling rate, and
        the time factor (resolution) set when starting the scope channel. See also
        set_sample_time

        Args:
            time (float): The time value in microseconds of one sample.

        Returns:
            float: The real-time duration for the scope functionality in milliseconds.
        """
        # - `self.scope_setup.channels`: a dictionary of all configured scope channels
        # - `self.scope_setup.get_dataset_size()`: returns the total size of one dataset in bytes
        # - `self.lnet.scope_data.data_array_size`: the total size of the data array in bytes

        # Get the total number of channels and the dataset size
        dataset_size = self.scope_setup.get_dataset_size()
        buffer_size = self.lnet.scope_data.data_array_size

        # Calculate the number of samples that fit in the buffer
        samples_in_buffer = buffer_size // dataset_size

        # Calculate the total time duration for the samples in the buffer
        total_time_microseconds = time * samples_in_buffer

        # Convert the total time to milliseconds
        total_time_milliseconds = total_time_microseconds / 1000

        logging.info(
            f"Total time for the scope functionality: {total_time_milliseconds} ms"
        )
        return (self.scope_setup.sample_time_factor + 1) * total_time_milliseconds

    # ------------------------------------------------------------------ scope streaming

    def supports_streaming(self) -> bool:
        """Return True if the firmware supports scope streaming (X2CSCOPE_STREAMING 1 in X2Cscope.c)."""
        return self.lnet.supports_streaming

    def start_stream(
        self,
        variables: List[Variable],
        stream_sample_time: int = 1,
        update_frequency_hz: Optional[float] = None,
        ring_samples: Optional[int] = None,
        auto_stream_sample_time: bool = True,
        keep_alive_s: float = 2.0,
    ) -> ScopeStream:
        """Start streaming variables continuously.

        Provisional: the streaming API (start_stream(), get_stream_data(), StreamData) may still change in a
        minor release while the firmware support is a release candidate (X2Cscope library v3.3-rc1).

        The scope either captures or streams: the device streams its scope channels, so starting a
        stream sends ``variables`` as the scope channels of the device (the channels set with
        :meth:`add_scope_channel` stay configured here and are sent again by the next
        :meth:`request_scope_data`). While the stream runs, :meth:`request_scope_data` raises
        RuntimeError; stop the stream to capture. A running capture is stopped by the start. A background
        thread receives the samples; collect them with :meth:`get_stream_data`.

        Args:
            variables: The variables to stream (1 to 8, each up to 8 bytes).
            stream_sample_time: Stream every n-th X2Cscope_Update() call; independent of set_sample_time().
            update_frequency_hz: Call rate of X2Cscope_Update(); gives StreamData.time and the keep-alive.
            ring_samples: Stream ring size on the device in samples (default: the whole scope buffer, which
                bridges the longest pauses of the link).
            auto_stream_sample_time: Raise the stream sample time while samples are lost and lower it again
                when the link has room (done by pyX2Cscope, not by the device).
            keep_alive_s: Device stops after this many s without a request (needs update_frequency_hz).

        Returns:
            ScopeStream: The running stream, with status, total_samples and total_lost.

        Raises:
            RuntimeError: If the firmware does not support streaming.
            ValueError: If no or too many variables are given, a variable is None, or a value is out of range.
            LNetDeviceError: If the device rejects the request, e.g. error 0x15 if the ring does not fit.
        """
        if not self.supports_streaming():
            raise RuntimeError("The firmware does not support scope streaming (build it with X2CSCOPE_STREAMING 1 in X2Cscope.c)")
        variables = list(variables or [])
        if not 1 <= len(variables) <= MAX_STREAM_CHANNELS:
            raise ValueError(f"start_stream() needs 1 to {MAX_STREAM_CHANNELS} variables, got {len(variables)}")
        if any(v is None for v in variables):
            raise ValueError("start_stream(): a variable is None (not found in the ELF file?)")
        channels = [StreamChannel(v.info.name, v.get_width(), v.bytes_to_value, v.info.address) for v in variables]
        names = [c.name for c in channels]
        if len(set(names)) != len(names):
            raise ValueError("start_stream(): a variable is given twice")
        self.stop_stream()
        setup = ScopeSetup()
        for variable in variables:
            setup.add_channel(get_variable_as_scope_channel(variable))
        setup.set_scope_state(SCOPE_STATE_IDLE)
        stream = ScopeStream(self.lnet, channels, update_frequency_hz, keep_alive_s or None)
        stream.start(max(1, stream_sample_time) - 1, RING_WHOLE_ARRAY if ring_samples is None else ring_samples,
                     auto_stream_sample_time, scope_setup=setup)
        self._stream = stream
        return stream

    def get_stream_data(self) -> StreamData:
        """Return the stream samples received since the last call (empty if no stream was started).

        Returns:
            StreamData: The ticks, the values per channel, the gaps and whether the stream stopped.
        """
        stream = self._stream
        return stream.get_data() if stream else StreamData()

    def is_streaming(self) -> bool:
        """Return True while a stream started with :meth:`start_stream` is running."""
        stream = self._stream
        return bool(stream and stream.running)

    def stop_stream(self):
        """Stop the stream. Samples not yet collected stay available in :meth:`get_stream_data`."""
        stream = self._stream
        if stream:
            stream.stop()

    def get_device_info(self):
        """Returns the device information as a dictionary.

        ``date`` and ``time`` are the build date and time of the firmware: the ``compilationDate`` the
        application passes to the X2Cscope library (``Mmm DDYYYY`` and ``HHMM``, e.g. ``"Mar 32019"``,
        ``"1220"``). Firmware that passes no build date sends dashes. ``monitor_date`` and
        ``monitor_time`` are the build date and time of the X2Cscope library itself.

        Returns:
            dict: ``processor_id``, ``uc_width``, ``date``, ``time``, ``monitor_date``, ``monitor_time``,
            ``monitor_version``, ``AppVer`` and ``dsp_state``.
        """
        device_info = self.variable_factory.device_info
        uc_width_value = "8-bit"
        if device_info.uc_width == UC_WIDTH_16BIT:
            uc_width_value = "16-bit"
        elif device_info.uc_width == UC_WIDTH_32BIT:
            uc_width_value = "32-bit"
        return {
            "processor_id": device_info.processor_id,
            "uc_width": uc_width_value,
            "date": device_info.app_date,
            "time": device_info.app_time,
            "monitor_date": device_info.monitor_date,
            "monitor_time": device_info.monitor_time,
            "monitor_version": device_info.monitor_version,
            "AppVer": device_info.app_version,
            "dsp_state": device_info.dsp_state,
        }

    def reset_device(self) -> ServiceResult:
        """Ask the device to reset.

        Whether a reset is possible is decided by the firmware: it may not support it, or not allow it
        at the moment. On success the device resets and the connection is lost; call :meth:`disconnect`
        and create a new connection once it is running again.

        Returns:
            ServiceResult: A ``(code, text)`` tuple. ``code`` is 0 (``result.success`` is True) if the device
            resets; otherwise ``text`` describes why it did not.

        Example:
            >>> code, text = x2c_scope.reset_device()
            >>> if code == 0:
            ...     x2c_scope.disconnect()
            ... else:
            ...     print(f"Reset not possible: {text}")
        """
        return self.lnet.reset_device()
