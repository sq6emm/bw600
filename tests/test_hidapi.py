"""macOS USB transport, tested against a fake ``hid`` module (runs on any system)."""
import sys
import threading
import time
import types

import pytest

import bw600.device as d
from bw600 import protocol as p
from test_protocol import LIVE, SETTINGS


class FakeHandle:
    """Behaves like hid.device from hidapi 0.16, with a BW600 behind it."""

    def __init__(self):
        self.written, self.replies = [], []
        self.idle_set = False
        self.is_open = self.unplugged = False
        self.open_error = ""
        self.busy = threading.Event()       # set while a blocking read is in progress
        self.release = None                 # when set to an Event, reads block on it
        self.closed_while_busy = False

    def open_path(self, path):
        assert isinstance(path, bytes)
        if self.open_error:
            raise OSError("open failed")
        self.is_open = True

    def error(self):
        return self.open_error or "Device is disconnected"

    def write(self, data):
        assert self.is_open
        if self.unplugged:
            return -1
        self.written.append(bytes(data))
        reply = {p.Cmd.READ_LIVE: LIVE, p.Cmd.READ_SETTINGS: SETTINGS}.get(data[4])
        if reply and self.idle_set:         # like the real one: silent until SET_IDLE
            self.replies.append(list(reply))
        return len(data)

    def read(self, max_length, timeout_ms=0):
        assert self.is_open
        assert timeout_ms > 0, "hidapi would block forever"
        if self.release:
            self.busy.set()
            self.release.wait(5)
            self.busy.clear()
            return []
        if self.unplugged:
            raise OSError("read error")
        if self.replies:
            return self.replies.pop(0)
        time.sleep(timeout_ms / 1000)
        return []

    def close(self):
        self.closed_while_busy |= self.busy.is_set()
        self.is_open = False


def _entry(path, usage=1, manufacturer="APP", product="ATORCH BW600 V2.0.5", serial="123"):
    return {"path": path, "usage": usage, "manufacturer_string": manufacturer,
            "product_string": product, "serial_number": serial}


@pytest.fixture
def hid(monkeypatch, tmp_path):
    fake = types.ModuleType("hid")
    fake.handle = FakeHandle()
    fake.device = lambda: fake.handle
    fake.entries = [_entry(b"DevSrvsID:42")]
    fake.enumerate = lambda vid, pid: fake.entries if (vid, pid) == (0x0483, 0x5750) else []
    monkeypatch.setitem(sys.modules, "hid", fake)
    monkeypatch.setattr(d.macusb, "set_idle", lambda path: setattr(fake.handle, "idle_set", True))
    monkeypatch.setattr(d, "IS_MACOS", True)
    monkeypatch.setattr(d, "BACKUP_DIR", str(tmp_path))
    return fake


def test_find_devices(hid):
    hid.entries = [_entry(b"DevSrvsID:42", usage=1), _entry(b"DevSrvsID:42", usage=2),
                   _entry(b"DevSrvsID:43", manufacturer="", product="", serial=None)]
    assert d.find_devices() == [d.DeviceInfo("DevSrvsID:42", "APP ATORCH BW600 V2.0.5", "123"),
                                d.DeviceInfo("DevSrvsID:43", "ATORCH BW600", "")]


def test_missing_hidapi_is_explained(hid, monkeypatch, capsys):
    from bw600.cli import main
    monkeypatch.setitem(sys.modules, "hid", None)       # makes "import hid" fail
    with pytest.raises(d.DeviceError, match="hidapi"):
        d.find_devices()
    assert main(["list"]) == 2
    assert "hidapi" in capsys.readouterr().err


def test_write_and_read(hid):
    dev = d.open_device("DevSrvsID:42")
    dev.write(p.poll_frame(p.Cmd.READ_LIVE))
    assert hid.handle.written == [b"\x00" + p.pad(p.poll_frame(p.Cmd.READ_LIVE))]
    assert len(hid.handle.written[0]) == 65
    assert dev.read(0.1) == LIVE
    assert dev.read(0.0001) is None                     # never rounds down to "forever"


def test_unplugged_raises_device_error(hid):
    dev = d.open_device("DevSrvsID:42")
    hid.handle.unplugged = True
    with pytest.raises(d.DeviceError, match="disconnected"):
        dev.write(p.read_settings_frame())
    with pytest.raises(d.DeviceError):
        dev.read(0.01)


def test_open_errors(hid):
    hid.handle.open_error = "(0xE00002C5) (iokit/common) exclusive access and device already open"
    with pytest.raises(d.DeviceError, match="another program"):
        d.open_device("DevSrvsID:42")
    hid.handle.open_error = "device mach entry not found with the given path"
    with pytest.raises(d.DeviceError, match="not found"):
        d.open_device("DevSrvsID:42")


def test_failed_set_idle_closes_the_device(hid, monkeypatch):
    def fail(path):
        raise OSError("SET_IDLE failed (0xE0005000)")
    monkeypatch.setattr(d.macusb, "set_idle", fail)
    with pytest.raises(d.DeviceError, match="SET_IDLE"):
        d.open_device("DevSrvsID:42")
    assert not hid.handle.is_open


def test_close_never_frees_the_handle_during_a_call(hid, monkeypatch):
    monkeypatch.setattr(d.HidapiDevice, "close_timeout", 0.05)
    dev = d.open_device("DevSrvsID:42")
    hid.handle.release = threading.Event()
    reader = threading.Thread(target=dev.read, args=(1,))
    reader.start()
    assert hid.handle.busy.wait(2)
    dev.close()                                         # gives up waiting, leaves the handle alone
    assert hid.handle.is_open
    hid.handle.release.set()
    reader.join(2)
    assert not hid.handle.is_open and not hid.handle.closed_while_busy
    with pytest.raises(d.DeviceError):
        dev.write(p.read_settings_frame())


def test_client_end_to_end(hid):
    dev = d.BW600(interval=0.02).start()
    deadline = time.monotonic() + 3
    while (dev.live is None or dev.settings is None) and time.monotonic() < deadline:
        time.sleep(0.01)
    assert dev.online and dev.info.serial == "123"
    assert dev.live.voltage == pytest.approx(12.013) and dev.settings.cutoff_voltage == 3.0
    assert dev.close(stop_load=True)
    assert b"\x00" + p.pad(p.run_frame(False)) in hid.handle.written
    assert not hid.handle.is_open
