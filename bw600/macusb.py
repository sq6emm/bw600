"""The one USB request the BW600 needs on macOS and hidapi can't send: HID SET_IDLE.

The BW600 accepts commands but doesn't send a single report until the host has sent
SET_IDLE. Linux does that for every HID device; macOS doesn't. It is a request to the
control endpoint, which IOUSBLib allows without opening the device, so it works while
the system's HID driver has it. The device remembers it until it is unplugged.
"""

from __future__ import annotations

import ctypes as C

_USB_DEVICE_CLIENT = "9DC7B780-9EC0-11D4-A54F-000A27052861"     # kIOUSBDeviceUserClientTypeID
_PLUGIN_INTERFACE = "C244E858-109C-11D4-91D4-0050E4C6426F"      # kIOCFPlugInInterfaceID
_USB_DEVICE_182 = "152FC496-4891-11D5-9D52-000A27801E86"        # kIOUSBDeviceInterfaceID182

# Positions in the COM style function tables of those interfaces.
_QUERY_INTERFACE, _RELEASE, _DEVICE_REQUEST_TO = 1, 3, 30

_SET_IDLE = (0x21, 0x0A, 0, 0)      # bmRequestType (class, interface), bRequest, wValue, wIndex
_TIMEOUT_MS = 1000


class _UUIDBytes(C.Structure):
    _fields_ = [("bytes", C.c_uint8 * 16)]


class _DevRequestTO(C.Structure):
    _fields_ = [("bmRequestType", C.c_uint8), ("bRequest", C.c_uint8), ("wValue", C.c_uint16),
                ("wIndex", C.c_uint16), ("wLength", C.c_uint16), ("pData", C.c_void_p),
                ("wLenDone", C.c_uint32), ("noDataTimeout", C.c_uint32), ("completionTimeout", C.c_uint32)]


def _load():
    cf = C.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    io = C.CDLL("/System/Library/Frameworks/IOKit.framework/IOKit")
    ptr, u32 = C.c_void_p, C.c_uint32
    for lib, name, res, args in (
            (cf, "CFStringCreateWithCString", ptr, [ptr, C.c_char_p, u32]),
            (cf, "CFUUIDCreateFromString", ptr, [ptr, ptr]),
            (cf, "CFUUIDGetUUIDBytes", _UUIDBytes, [ptr]),
            (cf, "CFRelease", None, [ptr]),
            (io, "IORegistryEntryIDMatching", ptr, [C.c_uint64]),
            (io, "IOServiceGetMatchingService", u32, [u32, ptr]),
            (io, "IORegistryEntryGetParentEntry", C.c_int, [u32, C.c_char_p, C.POINTER(u32)]),
            (io, "IOObjectConformsTo", u32, [u32, C.c_char_p]),
            (io, "IOObjectRelease", C.c_int, [u32]),
            (io, "IOCreatePlugInInterfaceForService", C.c_int,
             [u32, ptr, ptr, C.POINTER(ptr), C.POINTER(C.c_int32)]),
            (io, "IODestroyPlugInInterface", C.c_int, [ptr])):
        fn = getattr(lib, name)
        fn.restype, fn.argtypes = res, args
    return cf, io


def _call(obj, index: int, *args, argtypes=()) -> int:
    table = C.cast(obj, C.POINTER(C.POINTER(C.c_void_p)))[0]
    return C.CFUNCTYPE(C.c_int, C.c_void_p, *argtypes)(table[index])(obj, *args)


def _check(result: int, what: str) -> None:
    if result:
        raise OSError(f"{what} failed (0x{result & 0xFFFFFFFF:08X})")


def _usb_device(io, hid_registry_id: int) -> int:
    """The USB device that a HID service belongs to (to be released by the caller)."""
    entry = io.IOServiceGetMatchingService(0, io.IORegistryEntryIDMatching(hid_registry_id))
    while entry and not io.IOObjectConformsTo(entry, b"IOUSBHostDevice"):
        parent = C.c_uint32()
        error = io.IORegistryEntryGetParentEntry(entry, b"IOService", C.byref(parent))
        io.IOObjectRelease(entry)
        entry = 0 if error else parent.value
    if not entry:
        raise OSError("USB device not found")
    return entry


def set_idle(hidapi_path: str) -> None:
    """Send SET_IDLE to the device with this hidapi path ("DevSrvsID:<registry id>")."""
    cf, io = _load()

    def uuid(text):
        s = cf.CFStringCreateWithCString(None, text.encode(), 0x08000100)   # UTF-8
        try:
            return cf.CFUUIDCreateFromString(None, s)
        finally:
            cf.CFRelease(s)

    device = _usb_device(io, int(hidapi_path.rpartition(":")[2]))
    plugin, usb, score = C.c_void_p(), C.c_void_p(), C.c_int32()
    client_id, plugin_id, usb_id = uuid(_USB_DEVICE_CLIENT), uuid(_PLUGIN_INTERFACE), uuid(_USB_DEVICE_182)
    try:
        _check(io.IOCreatePlugInInterfaceForService(device, client_id, plugin_id, C.byref(plugin), C.byref(score)),
               "USB access")
        _check(_call(plugin, _QUERY_INTERFACE, cf.CFUUIDGetUUIDBytes(usb_id), C.byref(usb),
                     argtypes=(_UUIDBytes, C.POINTER(C.c_void_p))), "USB interface query")
        request = _DevRequestTO(*_SET_IDLE, 0, None, 0, _TIMEOUT_MS, _TIMEOUT_MS)
        _check(_call(usb, _DEVICE_REQUEST_TO, C.byref(request), argtypes=(C.POINTER(_DevRequestTO),)), "SET_IDLE")
    finally:
        if usb:
            _call(usb, _RELEASE)
        if plugin:
            io.IODestroyPlugInInterface(plugin)
        for ref in (client_id, plugin_id, usb_id):
            cf.CFRelease(ref)
        io.IOObjectRelease(device)
