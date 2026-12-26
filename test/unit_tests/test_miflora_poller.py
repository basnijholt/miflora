"""Tests for the miflora_poller module."""
import unittest
from unittest import mock

from test import HANDLE_READ_SENSOR_DATA, HANDLE_WRITE_MODE_CHANGE, INVALID_DATA
from test.helper import ConnectExceptionBackend, MockBackend, RWExceptionBackend

from btlewrap.base import BluetoothBackendException

from miflora.miflora_poller import (
    MI_BATTERY,
    MI_CONDUCTIVITY,
    MI_LIGHT,
    MI_MOISTURE,
    MI_TEMPERATURE,
    MiFloraPoller,
    format_bytes,
)


class TestMifloraPoller(unittest.TestCase):
    """Tests for the MiFloraPoller class."""

    # access to protected members is fine in testing
    # pylint: disable = protected-access

    TEST_MAC = "11:22:33:44:55:66"

    def test_format_bytes(self):
        """Test conversion of bytes to string."""
        self.assertEqual("AA BB 00", format_bytes([0xAA, 0xBB, 0x00]))

    def test_read_battery(self):
        """Test reading the battery level."""
        poller = MiFloraPoller(self.TEST_MAC, MockBackend)
        backend = self._get_backend(poller)
        backend.battery_level = 50
        self.assertEqual(50, poller.battery_level())
        self.assertEqual(50, poller.parameter_value(MI_BATTERY))
        self.assertEqual(0, len(backend.written_handles))

    def test_read_version(self):
        """Test reading the version number."""
        poller = MiFloraPoller(self.TEST_MAC, MockBackend)
        backend = self._get_backend(poller)
        backend.set_version(1, 2, 3)
        self.assertEqual("1.2.3", poller.firmware_version())
        self.assertEqual(0, len(backend.written_handles))

    def test_read_old_version(self):
        """Test reading data from old sensors.

        Old means: version < 2.6.6
        """
        poller = MiFloraPoller(self.TEST_MAC, MockBackend)
        backend = self._get_backend(poller)
        backend.set_version(2, 1, 0)

        backend.temperature = 32.5
        backend.moisture = 77
        backend.conductivity = 1234
        backend.brightness = 12345

        self.assertAlmostEqual(
            backend.temperature, poller.parameter_value(MI_TEMPERATURE), delta=0.11
        )
        self.assertEqual(backend.moisture, poller.parameter_value(MI_MOISTURE))
        self.assertEqual(backend.brightness, poller.parameter_value(MI_LIGHT))
        self.assertEqual(backend.conductivity, poller.parameter_value(MI_CONDUCTIVITY))
        self.assertEqual(0, len(backend.written_handles))

    def test_read_measurements(self):
        """Test reading data from new sensors.

        Here we expect some data being written to the sensor.
        """
        poller = MiFloraPoller(self.TEST_MAC, MockBackend)
        backend = self._get_backend(poller)

        backend.set_version(2, 7, 6)
        backend.temperature = 56.7
        backend.expected_write_handles.add(HANDLE_WRITE_MODE_CHANGE)

        self.assertAlmostEqual(
            backend.temperature, poller.parameter_value(MI_TEMPERATURE), delta=0.11
        )
        self.assertEqual(1, len(backend.written_handles))
        self.assertEqual(
            (HANDLE_WRITE_MODE_CHANGE, b"\xA0\x1F"), backend.written_handles[0]
        )

    def test_mode_change_sleep(self):
        """Test that a pause is inserted after the mode-change write.

        Some newer sensors (e.g. the 5C:85:7E series) need time to process
        the mode-change write before the sensor data can be read.
        """
        poller = MiFloraPoller(self.TEST_MAC, MockBackend)
        backend = self._get_backend(poller)
        backend.set_version(3, 3, 6)
        backend.expected_write_handles.add(HANDLE_WRITE_MODE_CHANGE)

        events = []
        original_write = backend.write_handle
        original_read = backend.read_handle

        def write_handle(handle, value):
            events.append(("write", handle))
            return original_write(handle, value)

        def read_handle(handle):
            if handle == HANDLE_READ_SENSOR_DATA:
                events.append(("read", handle))
            return original_read(handle)

        backend.write_handle = write_handle
        backend.read_handle = read_handle

        with mock.patch("miflora.miflora_poller.time.sleep") as sleep:
            sleep.side_effect = lambda _: events.append(("sleep", None))
            self.assertAlmostEqual(
                backend.temperature, poller.parameter_value(MI_TEMPERATURE), delta=0.11
            )

        sleep.assert_called_once_with(1)
        self.assertEqual(
            [
                ("write", HANDLE_WRITE_MODE_CHANGE),
                ("sleep", None),
                ("read", HANDLE_READ_SENSOR_DATA),
            ],
            events,
        )

    def test_invalid_data_old(self):
        """Check if reading of the data fails, when invalid data is received.

        Try this with an old version number.
        """
        poller = MiFloraPoller(self.TEST_MAC, MockBackend)
        backend = self._get_backend(poller)

        backend.set_version(2, 5, 0)

        backend.override_read_handles[HANDLE_READ_SENSOR_DATA] = INVALID_DATA
        with self.assertRaises(BluetoothBackendException):
            poller.parameter_value(MI_TEMPERATURE)

    def test_invalid_data_new(self):
        """Check if reading of the data fails, when invalid data is received.

        Try this with a new version number.
        """
        poller = MiFloraPoller(self.TEST_MAC, MockBackend)
        backend = self._get_backend(poller)

        backend.set_version(2, 7, 6)

        backend.override_read_handles[HANDLE_READ_SENSOR_DATA] = INVALID_DATA
        with self.assertRaises(BluetoothBackendException):
            poller.parameter_value(MI_TEMPERATURE)

    def test_name(self):
        """Check reading of the sensor name."""
        poller = MiFloraPoller(self.TEST_MAC, MockBackend)
        backend = self._get_backend(poller)
        backend.name = "my sensor name"

        self.assertEqual(backend.name, poller.name())

    def test_negative_temperature(self):
        """Test with negative temperature."""
        poller = MiFloraPoller(self.TEST_MAC, MockBackend)
        backend = self._get_backend(poller)
        backend.handle_0x35_raw = bytes(
            b"\x53\xFF\x00\x00\x00\x00\x00\x00\x00\x00\x02\x3C\x00\xFB\x34\x9B"
        )
        self.assertAlmostEqual(
            -17.3, poller.parameter_value(MI_TEMPERATURE), delta=0.01
        )

    def test_hight_brightness(self):
        """Test with negative temperature."""
        poller = MiFloraPoller(self.TEST_MAC, MockBackend)
        backend = self._get_backend(poller)
        backend.handle_0x35_raw = bytes(
            b"\xBB\x00\x00\xFF\xFF\x00\x00\x20\x0D\x03\x00\x00\x00\x00\x00\x00"
        )
        self.assertEqual(65535, poller.parameter_value(MI_LIGHT))

    def test_ropot(self):
        """Test the ropot sensor."""
        poller = MiFloraPoller(self.TEST_MAC, MockBackend)
        backend = self._get_backend(poller)
        backend.handle_0x35_raw = bytes(
            b"\xc8\x00\x00\x00\x00\x00\x00\x05\x1e\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"
        )
        self.assertAlmostEqual(20, poller.parameter_value(MI_TEMPERATURE), delta=0.01)
        self.assertEqual(5, poller.parameter_value(MI_MOISTURE))
        self.assertEqual(30, poller.parameter_value(MI_CONDUCTIVITY))

    def test_clear_cache(self):
        """Test with negative temperature."""
        poller = MiFloraPoller(self.TEST_MAC, MockBackend)
        backend = self._get_backend(poller)

        self.assertFalse(poller.cache_available())
        backend.temperature = 1.0
        self.assertAlmostEqual(1.0, poller.parameter_value(MI_TEMPERATURE), delta=0.01)
        self.assertTrue(poller.cache_available())

        # data is taken from cache, new value is ignored
        backend.temperature = 2.0
        self.assertAlmostEqual(1.0, poller.parameter_value(MI_TEMPERATURE), delta=0.01)

        self.assertTrue(poller.cache_available())
        poller.clear_cache()
        self.assertFalse(poller.cache_available())

        backend.temperature = 3.0
        self.assertAlmostEqual(3.0, poller.parameter_value(MI_TEMPERATURE), delta=0.01)
        self.assertTrue(poller.cache_available())

    def test_no_answer_data(self):
        """Sensor returns None for handle 0x35.

        Check that this triggers the right exception.
        """
        poller = MiFloraPoller(self.TEST_MAC, MockBackend)
        backend = self._get_backend(poller)
        backend.handle_0x35_raw = None
        with self.assertRaises(BluetoothBackendException):
            poller.parameter_value(MI_TEMPERATURE)

    def test_no_answer_name(self):
        """Sensor returns None for handle 0x03.

        Check that this triggers the right exception.
        """
        poller = MiFloraPoller(self.TEST_MAC, MockBackend)
        backend = self._get_backend(poller)
        backend.handle_0x03_raw = None
        with self.assertRaises(BluetoothBackendException):
            poller.name()

    def test_no_answer_version(self):
        """Sensor returns None for handle 0x03.

        Check that this triggers the right exception.
        """
        poller = MiFloraPoller(self.TEST_MAC, MockBackend)
        backend = self._get_backend(poller)
        backend.handle_0x38_raw = None
        with self.assertRaises(BluetoothBackendException):
            poller.name()

    def test_connect_exception(self):
        """Test reaction when getting a BluetoothBackendException."""
        poller = MiFloraPoller(self.TEST_MAC, ConnectExceptionBackend)
        with self.assertRaises(BluetoothBackendException):
            poller.firmware_version()
        with self.assertRaises(BluetoothBackendException):
            poller.name()
        with self.assertRaises(BluetoothBackendException):
            poller.parameter_value(MI_MOISTURE)
        with self.assertRaises(BluetoothBackendException):
            poller.parameter_value(MI_MOISTURE)

    def test_rw_exception(self):
        """Test reaction when getting a BluetoothBackendException."""
        poller = MiFloraPoller(self.TEST_MAC, RWExceptionBackend)
        with self.assertRaises(BluetoothBackendException):
            poller.firmware_version()
        with self.assertRaises(BluetoothBackendException):
            poller.name()
        with self.assertRaises(BluetoothBackendException):
            poller.parameter_value(MI_MOISTURE)
        with self.assertRaises(BluetoothBackendException):
            poller.parameter_value(MI_MOISTURE)

    def test_get_history(self):
        """Test getting the history from the device.

        The test data is copy-and-paste from a real sensor.
        """
        poller = MiFloraPoller(self.TEST_MAC, MockBackend)
        backend = self._get_backend(poller)
        backend.history_info = (
            b"\x02\x006E\xf2\x11\x08\x00\xe8\x15\x08\x00\x00\x00\x00\x00"
        )
        backend.history_data = [
            b"\x30\x42\x15\x00\xC1\x00\x00\x00\x00\x00\x00\x1E\x87\x02\x00\x00",
            b"\x20\x34\x15\x00\xC1\x00\x00\x00\x00\x00\x00\x1E\x8C\x02\x00\x00",
        ]
        backend.local_time = b"\xd8I\x15\x00"
        history = poller.fetch_history()
        self.assertEqual(2, len(history))

        entry = history[0]
        self.assertAlmostEqual(entry.temperature, 19.3, 0.01)
        self.assertEqual(entry.moisture, 30)
        self.assertEqual(entry.light, 0)
        self.assertEqual(entry.conductivity, 647)
        self.assertEqual(entry.device_time, 1393200)
        self.assertIsNotNone(entry.wall_time)

    @staticmethod
    def _get_backend(poller):
        """Get the backend from a MiFloraPoller object."""
        return poller._bt_interface._backend
