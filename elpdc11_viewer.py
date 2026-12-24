#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ELPDC11 UVC viewer (Linux / V4L2).

Основано на реверс-инжиниринге официальных драйверов Epson для ELPDC11:

  * TWAIN_DC_2.0.5.exe -> edctwn.ds (TWAIN-драйвер):
      - перечисляет DirectShow Video Input Device (CLSID_SystemDeviceEnum /
        CLSID_VideoInputDeviceCategory);
      - ищет в DevicePath строку "vid_04b8&pid_0f01" (Epson ELPDC11,
        VID:PID 04B8:0F01);
      - строит граф Device Filter -> Sample Grabber и получает кадры через
        IAMStreamConfig;
      - использует MEDIASUBTYPE_YUY2 ("YUY2") и MEDIASUBTYPE_MJPG ("MJPG"),
        разрешения перечисляет из возможностей UVC-камеры (до 1600x1200 / UXGA).
    То есть ELPDC11 в режиме USB Mode = Application является обычной UVC-камерой.
    В Linux её штатно обслуживает драйвер uvcvideo, а пользовательский доступ
    идёт через V4L2. Этот скрипт работает с V4L2 напрямую (ctypes + ioctl),
    повторяя логику драйвера: выбор камеры Epson, MJPEG/YUY2, перечисление
    форматов/разрешений/кадровых интервалов.

  * epson17468.exe -> ELPDCBM.exe / emxunit.dll / edcbmm.exe (Button Manager):
      - кнопки/зум читаются через UVC Extension Unit (emxunit.dll,
        IKsNodeControl/IExtensionUnit) и HID feature reports (HidD_GetFeature);
      - видеопоток для просмотра это не затрагивает.

Запуск:
    ./elpdc11_viewer.py                 # автоопределение ELPDC11 и показ видео
    ./elpdc11_viewer.py --list          # список /dev/video*, форматов и разрешений
    ./elpdc11_viewer.py --resolution 1280x1024 --format mjpg
    ./elpdc11_viewer.py --device /dev/video0
    ./elpdc11_viewer.py --test-pattern  # проверка GUI без камеры

Клавиши в окне:
    1..6       QVGA/VGA/SVGA/XGA/SXGA/UXGA
    M          переключить MJPEG <-> YUYV
    S          сохранить снимок (JPEG для MJPEG-потока, PNG для YUYV)
    F          полноэкранный режим
    R          переоткрыть устройство
    Q / Esc    выход

Зависимости: Python 3, GTK 3 + PyGObject (gi, GdkPixbuf, Pango; есть в системе),
libswscale из FFmpeg для быстрой конвертации YUYV->RGBA (если нет — медленный
Pure-Python fallback).
"""

import argparse
import ctypes
import datetime
import errno
import os
import re
import select
import struct
import sys
import threading
import time
from collections import deque
from ctypes import (CDLL, POINTER, Structure, Union, byref, c_char, c_int,
                    c_long, c_ubyte, c_uint8, c_uint32, c_uint64, c_void_p,
                    cast, sizeof, string_at)

# ---------------------------------------------------------------------------
# Известные USB ID из драйверов Epson (edctwn.ds / ELPDCBM.exe)
# ---------------------------------------------------------------------------
EPSON_VID = "04b8"
ELPDC11_PID = "0f01"
KNOWN_EPSON_IDS = {
    "0f01": "Epson ELPDC11",
    "0c05": "Epson Document Camera (Button Manager)",
    "0c02": "Epson Document Camera (Button Manager)",
}
# Имена режимов из руководства ELPDC11 (USB: QVGA/VGA/SVGA/SXGA/XGA/UXGA)
RES_PRESETS = {
    "qvga": (320, 240),
    "vga": (640, 480),
    "svga": (800, 600),
    "xga": (1024, 768),
    "sxga": (1280, 1024),
    "uxga": (1600, 1200),
}
PRESET_ORDER = ["qvga", "vga", "svga", "xga", "sxga", "uxga"]

# ---------------------------------------------------------------------------
# V4L2 ioctl / structures (linux/videodev2.h, x86_64 layout проверен sizeof)
# ---------------------------------------------------------------------------
VIDIOC_QUERYCAP = 0x80685600
VIDIOC_ENUM_FMT = 0xC0405602
VIDIOC_G_FMT = 0xC0D05604
VIDIOC_S_FMT = 0xC0D05605
VIDIOC_REQBUFS = 0xC0145608
VIDIOC_QUERYBUF = 0xC0585609
VIDIOC_QBUF = 0xC058560F
VIDIOC_DQBUF = 0xC0585611
VIDIOC_STREAMON = 0x40045612
VIDIOC_STREAMOFF = 0x40045613
VIDIOC_G_PARM = 0xC0CC5615
VIDIOC_S_PARM = 0xC0CC5616
VIDIOC_ENUM_FRAMESIZES = 0xC02C564A
VIDIOC_ENUM_FRAMEINTERVALS = 0xC034564B

V4L2_BUF_TYPE_VIDEO_CAPTURE = 1
V4L2_MEMORY_MMAP = 1
V4L2_FIELD_ANY = 0
V4L2_CAP_VIDEO_CAPTURE = 0x00000001
V4L2_CAP_VIDEO_OUTPUT = 0x00000002
V4L2_CAP_VIDEO_OVERLAY = 0x00000004
V4L2_CAP_STREAMING = 0x04000000
V4L2_CAP_DEVICE_CAPS = 0x80000000
V4L2_FRMSIZE_TYPE_DISCRETE = 1
V4L2_FRMSIZE_TYPE_STEPWISE = 3
V4L2_FRMIVAL_TYPE_DISCRETE = 1
V4L2_FRMIVAL_TYPE_STEPWISE = 3


class V4L2Capability(Structure):
    _fields_ = [
        ("driver", c_char * 16),
        ("card", c_char * 32),
        ("bus_info", c_char * 32),
        ("version", c_uint32),
        ("capabilities", c_uint32),
        ("device_caps", c_uint32),
        ("reserved", c_uint32 * 3),
    ]


class V4L2FmtDesc(Structure):
    _fields_ = [
        ("index", c_uint32),
        ("type", c_uint32),
        ("flags", c_uint32),
        ("description", c_char * 32),
        ("pixelformat", c_uint32),
        ("mbus_code", c_uint32),
        ("reserved", c_uint32 * 3),
    ]


class V4L2FrmSizeDiscrete(Structure):
    _fields_ = [("width", c_uint32), ("height", c_uint32)]


class V4L2FrmSizeStepwise(Structure):
    _fields_ = [
        ("min_width", c_uint32), ("max_width", c_uint32), ("step_width", c_uint32),
        ("min_height", c_uint32), ("max_height", c_uint32), ("step_height", c_uint32),
    ]


class V4L2FrmSizeUnion(Union):
    _fields_ = [("discrete", V4L2FrmSizeDiscrete), ("stepwise", V4L2FrmSizeStepwise)]


class V4L2FrmSizeEnum(Structure):
    _fields_ = [
        ("index", c_uint32),
        ("pixel_format", c_uint32),
        ("type", c_uint32),
        ("u", V4L2FrmSizeUnion),
        ("reserved", c_uint32 * 2),
    ]


class V4L2Fract(Structure):
    _fields_ = [("numerator", c_uint32), ("denominator", c_uint32)]


class V4L2FrmIvalStepwise(Structure):
    _fields_ = [("min", V4L2Fract), ("max", V4L2Fract), ("step", V4L2Fract)]


class V4L2FrmIvalUnion(Union):
    _fields_ = [("discrete", V4L2Fract), ("stepwise", V4L2FrmIvalStepwise)]


class V4L2FrmIvalEnum(Structure):
    _fields_ = [
        ("index", c_uint32),
        ("pixel_format", c_uint32),
        ("width", c_uint32),
        ("height", c_uint32),
        ("type", c_uint32),
        ("u", V4L2FrmIvalUnion),
        ("reserved", c_uint32 * 2),
    ]


class V4L2Format(Structure):
    # type @0, padding @4, union fmt @8 (200 bytes) -> sizeof == 208
    _fields_ = [
        ("type", c_uint32),
        ("_pad", c_uint32),
        ("fmt", c_ubyte * 200),
    ]


class V4L2RequestBuffers(Structure):
    _fields_ = [
        ("count", c_uint32),
        ("type", c_uint32),
        ("memory", c_uint32),
        ("capabilities", c_uint32),
        ("reserved", c_uint32),
    ]


class V4L2Timeval(Structure):
    _fields_ = [("tv_sec", c_long), ("tv_usec", c_long)]


class V4L2Buffer(Structure):
    _fields_ = [
        ("index", c_uint32),
        ("type", c_uint32),
        ("bytesused", c_uint32),
        ("flags", c_uint32),
        ("field", c_uint32),
        ("_pad", c_uint32),
        ("timestamp", V4L2Timeval),
        ("timecode", c_ubyte * 16),
        ("sequence", c_uint32),
        ("memory", c_uint32),
        ("m", c_uint64),
        ("length", c_uint32),
        ("reserved2", c_uint32),
        ("request_fd", c_int),
        ("_pad2", c_int),
    ]


class V4L2StreamParm(Structure):
    # type @0, union parm @4 (200 bytes) -> sizeof == 204
    _fields_ = [
        ("type", c_uint32),
        ("parm", c_ubyte * 200),
    ]


# Проверка раскладки структур (для x86_64 Linux)
if sizeof(V4L2Buffer) != 88 or sizeof(V4L2Format) != 208:
    raise RuntimeError(
        "Неожиданный размер структур V4L2 (%d/%d). "
        "Скрипт рассчитан на x86_64 Linux." % (sizeof(V4L2Buffer), sizeof(V4L2Format))
    )

_libc = CDLL(None, use_errno=True)
_libc.ioctl.argtypes = [c_int, ctypes.c_ulong, c_void_p]
_libc.ioctl.restype = c_int


def xioctl(fd, request, arg):
    """ioctl с автоматическим поднятием errno."""
    ret = _libc.ioctl(fd, request, byref(arg))
    if ret == -1:
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err))
    return ret


def _cstr(arr):
    raw = bytes(arr)
    return raw.split(b"\x00", 1)[0].decode("utf-8", "replace").strip()


def fourcc_to_str(fourcc):
    return struct.pack("<I", fourcc).decode("latin1")


def str_to_fourcc(text):
    return struct.unpack("<I", text.encode("latin1"))[0]


def fourcc_human(fourcc):
    s = fourcc_to_str(fourcc).strip()
    return {
        "MJPG": "MJPEG",
        "JPEG": "JPEG",
        "YUYV": "YUY2",
        "UYVY": "UYVY",
        "RGB3": "RGB24",
        "BGR3": "BGR24",
        "NV12": "NV12",
        "H264": "H.264",
    }.get(s, s)


def fourcc_name(fourcc):
    """Короткое имя пиксельного формата ('MJPG', 'YUYV', ...)."""
    return fourcc_to_str(fourcc).strip()


def effective_caps(cap):
    if (cap.capabilities & V4L2_CAP_DEVICE_CAPS) and cap.device_caps:
        return cap.device_caps
    return cap.capabilities


def query_cap(fd):
    cap = V4L2Capability()
    xioctl(fd, VIDIOC_QUERYCAP, cap)
    return cap


def get_usb_ids(devnode):
    """Определяет VID:PID через sysfs (/sys/class/video4linux/videoN/...)."""
    node = os.path.basename(os.path.realpath(devnode))
    p = os.path.realpath("/sys/class/video4linux/%s/device" % node)
    for _ in range(8):
        vid_f = os.path.join(p, "idVendor")
        pid_f = os.path.join(p, "idProduct")
        if os.path.isfile(vid_f) and os.path.isfile(pid_f):
            try:
                vid = open(vid_f).read().strip().lower()
                pid = open(pid_f).read().strip().lower()
                return vid, pid
            except OSError:
                break
        parent = os.path.dirname(p)
        if parent == p:
            break
        p = parent
    return None, None


def enum_frame_sizes(fd, pixfmt):
    """Возвращает список размеров: ('discrete', w, h) или ('stepwise', minw,maxw,stepw,minh,maxh,steph)."""
    res = []
    idx = 0
    while idx < 256:
        fse = V4L2FrmSizeEnum()
        fse.index = idx
        fse.pixel_format = pixfmt
        try:
            xioctl(fd, VIDIOC_ENUM_FRAMESIZES, fse)
        except OSError as exc:
            if exc.errno in (errno.EINVAL, errno.ENOTTY, errno.EOPNOTSUPP):
                break
            raise
        if fse.type == V4L2_FRMSIZE_TYPE_DISCRETE:
            d = fse.u.discrete
            res.append(("discrete", int(d.width), int(d.height)))
        elif fse.type == V4L2_FRMSIZE_TYPE_STEPWISE:
            s = fse.u.stepwise
            res.append(("stepwise", int(s.min_width), int(s.max_width), int(s.step_width),
                        int(s.min_height), int(s.max_height), int(s.step_height)))
            break
        else:
            break
        idx += 1
    return res


def enum_frame_intervals(fd, pixfmt, width, height):
    """Список (num, den) для discrete-интервалов; для stepwise вернёт границы как discrete."""
    res = []
    idx = 0
    while idx < 256:
        fie = V4L2FrmIvalEnum()
        fie.index = idx
        fie.pixel_format = pixfmt
        fie.width = width
        fie.height = height
        try:
            xioctl(fd, VIDIOC_ENUM_FRAMEINTERVALS, fie)
        except OSError as exc:
            if exc.errno in (errno.EINVAL, errno.ENOTTY, errno.EOPNOTSUPP):
                break
            raise
        if fie.type == V4L2_FRMIVAL_TYPE_DISCRETE:
            fr = fie.u.discrete
            if fr.numerator and fr.denominator:
                res.append((int(fr.numerator), int(fr.denominator)))
        elif fie.type == V4L2_FRMIVAL_TYPE_STEPWISE:
            sw = fie.u.stepwise
            # добавляем min/max как кандидатов
            if sw.min.numerator and sw.min.denominator:
                res.append((int(sw.min.numerator), int(sw.min.denominator)))
            if sw.max.numerator and sw.max.denominator:
                res.append((int(sw.max.numerator), int(sw.max.denominator)))
            break
        else:
            break
        idx += 1
    return res


def interval_to_fps(num, den):
    if not num:
        return 0.0
    return float(den) / float(num)


def format_interval_list(ivals):
    if not ivals:
        return "fps n/a"
    vals = []
    for num, den in ivals:
        fps = interval_to_fps(num, den)
        if fps <= 0:
            continue
        if abs(fps - round(fps)) < 0.05:
            vals.append("%d" % round(fps))
        else:
            vals.append("%.1f" % fps)
    return "/".join(vals) + " fps"


def enum_formats(fd, with_sizes=True, with_fps=False):
    """Возвращает список словарей описаний форматов (ENUM_FMT)."""
    out = []
    idx = 0
    while idx < 64:
        desc = V4L2FmtDesc()
        desc.index = idx
        desc.type = V4L2_BUF_TYPE_VIDEO_CAPTURE
        try:
            xioctl(fd, VIDIOC_ENUM_FMT, desc)
        except OSError as exc:
            if exc.errno in (errno.EINVAL, errno.ENOTTY, errno.EOPNOTSUPP):
                break
            raise
        item = {
            "index": idx,
            "pixelformat": int(desc.pixelformat),
            "name": fourcc_name(desc.pixelformat),
            "human": fourcc_human(desc.pixelformat),
            "description": _cstr(desc.description),
            "flags": int(desc.flags),
            "sizes": [],
        }
        if with_sizes:
            sizes = enum_frame_sizes(fd, desc.pixelformat)
            item["sizes"] = sizes
            if with_fps:
                item["fps_by_size"] = {}
                for sz in sizes:
                    if sz[0] == "discrete":
                        _, w, h = sz
                        item["fps_by_size"][(w, h)] = enum_frame_intervals(
                            fd, desc.pixelformat, w, h)
        out.append(item)
        idx += 1
    return out


def fmt_size_list(sizes):
    parts = []
    for sz in sizes:
        if sz[0] == "discrete":
            parts.append("%dx%d" % (sz[1], sz[2]))
        else:
            _, minw, maxw, stepw, minh, maxh, steph = sz
            parts.append("%dx%d..%dx%d (step %dx%d)" % (minw, minh, maxw, maxh, stepw, steph))
    return ", ".join(parts) if parts else "размеры не перечисляются"


def parse_resolution_arg(value):
    """'auto'/'max'/'1280x1024'/'sxga' -> None | ('max',) | (w, h)."""
    if value is None:
        return None
    v = value.strip().lower()
    if v in ("auto", ""):
        return None
    if v == "max":
        return "max"
    if v in RES_PRESETS:
        return RES_PRESETS[v]
    m = re.match(r"^(\d+)\s*[x*х]\s*(\d+)$", v)
    if not m:
        raise argparse.ArgumentTypeError(
            "Неверное разрешение '%s' (пример: 1280x1024, sxga, auto, max)" % value)
    w, h = int(m.group(1)), int(m.group(2))
    if w <= 0 or h <= 0:
        raise argparse.ArgumentTypeError("Разрешение должно быть положительным")
    return (w, h)


def scan_video_nodes():
    nodes = []
    try:
        names = os.listdir("/dev")
    except OSError:
        return nodes
    for n in names:
        if re.match(r"^video\d+$", n):
            nodes.append(os.path.join("/dev", n))
    nodes.sort(key=lambda p: int(p.rsplit("video", 1)[1]))
    return nodes


def probe_node(path):
    """Краткая информация об узле V4L2 (без выбора формата)."""
    info = {"path": path, "ok": False, "error": None, "capture": False,
            "card": "", "driver": "", "bus": "", "vid": None, "pid": None}
    info["vid"], info["pid"] = get_usb_ids(path)
    fd = None
    try:
        fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
    except OSError:
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        except OSError as exc:
            info["error"] = str(exc)
            return info
    try:
        cap = query_cap(fd)
        caps = effective_caps(cap)
        info["ok"] = True
        info["card"] = _cstr(cap.card)
        info["driver"] = _cstr(cap.driver)
        info["bus"] = _cstr(cap.bus_info)
        info["capture"] = bool(caps & V4L2_CAP_VIDEO_CAPTURE)
        info["streaming"] = bool(caps & V4L2_CAP_STREAMING)
        info["caps"] = caps
    except OSError as exc:
        info["error"] = str(exc)
    finally:
        if fd is not None:
            os.close(fd)
    return info


def node_score(info):
    if not info.get("ok") or not info.get("capture"):
        return -1
    score = 0
    vid, pid = info.get("vid"), info.get("pid")
    card = (info.get("card") or "").lower()
    if vid == EPSON_VID and pid == ELPDC11_PID:
        score += 1000
    elif vid == EPSON_VID:
        score += 700
    if "elpdc" in card or "epson" in card:
        score += 400
    if info.get("streaming"):
        score += 10
    return score


def list_devices(show_formats=True):
    nodes = scan_video_nodes()
    if not nodes:
        print("Устройства /dev/video* не найдены.")
        print("Подключите ELPDC11 по USB (Type-B), включите на камере:")
        print("  Menu -> Function -> USB Mode -> Application")
        print("И проверьте, что у пользователя есть доступ к /dev/video* (группа video).")
        return 1
    for path in nodes:
        info = probe_node(path)
        usb = ""
        if info.get("vid") and info.get("pid"):
            usb = " [%s:%s]" % (info["vid"], info["pid"])
            if info["vid"] == EPSON_VID and info["pid"] in KNOWN_EPSON_IDS:
                usb += " %s" % KNOWN_EPSON_IDS[info["pid"]]
        if not info["ok"]:
            print("%s: ошибка доступа/опроса (%s)" % (path, info["error"]))
            continue
        kind = "video capture" if info["capture"] else "не capture (например, metadata)"
        print("%s%s" % (path, usb))
        print("  card: %s | driver: %s | bus: %s | %s" % (
            info["card"] or "?", info["driver"] or "?", info["bus"] or "?", kind))
        if not info["capture"] or not show_formats:
            continue
        fd = None
        try:
            fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
            fmts = enum_formats(fd, with_sizes=True, with_fps=True)
            if not fmts:
                print("  форматы не перечисляются драйвером")
            for f in fmts:
                print("  %s %s (%s)" % (f["name"], f["human"], f["description"] or "-"))
                if not f["sizes"]:
                    print("    размеры: n/a")
                    continue
                for sz in f["sizes"]:
                    if sz[0] == "discrete":
                        _, w, h = sz
                        ivals = f.get("fps_by_size", {}).get((w, h), [])
                        print("    %dx%d  [%s]" % (w, h, format_interval_list(ivals)))
                    else:
                        _, minw, maxw, stepw, minh, maxh, steph = sz
                        print("    range %dx%d..%dx%d step %dx%d" % (
                            minw, minh, maxw, maxh, stepw, steph))
        except OSError as exc:
            print("  ошибка перечисления форматов: %s" % exc)
        finally:
            if fd is not None:
                os.close(fd)
    return 0


def pick_device(explicit=None):
    if explicit:
        if not os.path.exists(explicit):
            raise RuntimeError("Устройство %s не найдено." % explicit)
        info = probe_node(explicit)
        if not info.get("ok"):
            raise RuntimeError("Не удалось открыть %s: %s" % (explicit, info.get("error")))
        if not info.get("capture"):
            raise RuntimeError(
                "%s не является узлом видеозахвата (возможно, это metadata-узел UVC; "
                "попробуйте соседний /dev/videoN)." % explicit)
        return explicit, info
    nodes = scan_video_nodes()
    if not nodes:
        raise RuntimeError(
            "Устройства /dev/video* не найдены.\n"
            "Проверьте: кабель USB Type-B, на камере Function -> USB Mode -> Application.\n"
            "Без камеры можно проверить окно командой: %s --test-pattern" %
            os.path.basename(sys.argv[0]))
    infos = [probe_node(p) for p in nodes]
    captures = [i for i in infos if i.get("ok") and i.get("capture")]
    if not captures:
        raise RuntimeError(
            "Найдены /dev/video*, но ни один не поддерживает V4L2 video capture.\n"
            "Проверьте права доступа (группа video) и режим USB Mode = Application.")
    captures.sort(key=lambda i: (-node_score(i), i["path"]))
    chosen = captures[0]
    if node_score(chosen) < 1000:
        # не ELPDC11: предупредим в статусе, но работать можно
        pass
    return chosen["path"], chosen


# ---------------------------------------------------------------------------
# V4L2 capture
# ---------------------------------------------------------------------------
class CaptureError(RuntimeError):
    pass


class V4L2Capture:
    """Открывает V4L2-устройство, выбирает формат/разрешение, отдаёт кадры."""

    def __init__(self, device, prefer_format="auto", requested_res=None,
                 requested_fps=30.0, max_auto_res=(1600, 1200)):
        self.device = device
        self.mmap_buffers = []
        self.streaming = False
        self.count = 4
        self.actual = {}
        self.fd = None
        try:
            self._open()
            self._select_and_configure(prefer_format, requested_res,
                                       requested_fps, max_auto_res)
            self._setup_buffers()
        except Exception:
            self.close()
            raise

    def _open(self):
        self.fd = os.open(self.device, os.O_RDWR | os.O_NONBLOCK)
        cap = query_cap(self.fd)
        caps = effective_caps(cap)
        if not (caps & V4L2_CAP_VIDEO_CAPTURE):
            raise CaptureError(
                "%s не является устройством видеозахвата V4L2" % self.device)
        if not (caps & V4L2_CAP_STREAMING):
            raise CaptureError("%s не поддерживает потоковый ввод (V4L2_CAP_STREAMING)" % self.device)
        self.cap = cap
        self.card = _cstr(cap.card)
        self.driver = _cstr(cap.driver)
        self.bus = _cstr(cap.bus_info)
        self.vid, self.pid = get_usb_ids(self.device)

    def _g_fmt(self):
        f = V4L2Format()
        f.type = V4L2_BUF_TYPE_VIDEO_CAPTURE
        xioctl(self.fd, VIDIOC_G_FMT, f)
        w, h, pf, field, bpl, sizeimage = struct.unpack_from("<IIIIII", bytes(f.fmt), 0)
        return {"width": w, "height": h, "pixelformat": pf, "field": field,
                "bytesperline": bpl, "sizeimage": sizeimage}

    def _s_fmt(self, width, height, pixfmt):
        f = V4L2Format()
        f.type = V4L2_BUF_TYPE_VIDEO_CAPTURE
        raw = bytearray(200)
        struct.pack_into("<IIIIII", raw, 0, width, height, pixfmt,
                         V4L2_FIELD_ANY, 0, 0)
        ctypes.memmove(ctypes.addressof(f) + 8, bytes(raw), 200)
        xioctl(self.fd, VIDIOC_S_FMT, f)
        data = ctypes.string_at(ctypes.addressof(f) + 8, 200)
        w, h, pf, field, bpl, sizeimage = struct.unpack_from("<IIIIII", data, 0)
        return {"width": w, "height": h, "pixelformat": pf, "field": field,
                "bytesperline": bpl, "sizeimage": sizeimage}

    def _get_parm(self):
        p = V4L2StreamParm()
        p.type = V4L2_BUF_TYPE_VIDEO_CAPTURE
        try:
            xioctl(self.fd, VIDIOC_G_PARM, p)
        except OSError:
            return None
        data = ctypes.string_at(ctypes.addressof(p) + 4, 200)
        num, den = struct.unpack_from("<II", data, 8)
        if num and den:
            return interval_to_fps(num, den)
        return None

    def _set_parm(self, fps):
        if not fps or fps <= 0:
            return None
        p = V4L2StreamParm()
        raw = bytearray(200)
        # capturable @ parm+0, capturemode @ +4, timeperframe @ +8 (num, den)
        struct.pack_into("<IIII", raw, 0, 0, 0, 1, max(1, int(round(fps))))
        p.type = V4L2_BUF_TYPE_VIDEO_CAPTURE
        ctypes.memmove(ctypes.addressof(p) + 4, bytes(raw), 200)
        try:
            xioctl(self.fd, VIDIOC_S_PARM, p)
        except OSError:
            return None
        data = ctypes.string_at(ctypes.addressof(p) + 4, 200)
        num, den = struct.unpack_from("<II", data, 8)
        if num and den:
            return interval_to_fps(num, den)
        return fps

    def _select_and_configure(self, prefer_format, requested_res,
                              requested_fps, max_auto_res):
        fmts = enum_formats(self.fd, with_sizes=True, with_fps=False)
        by_name = {}
        for f in fmts:
            by_name.setdefault(f["name"], f)

        # Порядок предпочтений: как в драйвере Epson (YUY2/MJPG), MJPEG выгоднее по USB.
        pref = (prefer_format or "auto").lower()
        if pref in ("mjpg", "mjpeg", "auto"):
            order = ["MJPG", "JPEG", "YUYV", "UYVY"]
        elif pref in ("yuyv", "yuy2"):
            order = ["YUYV", "UYVY", "MJPG", "JPEG"]
        else:
            order = ["MJPG", "JPEG", "YUYV", "UYVY"]
        chosen_fmt = None
        for name in order:
            if name in by_name:
                chosen_fmt = by_name[name]
                break
        if chosen_fmt is None:
            # неизвестный, но, возможно, декодируемый формат — попробуем первый
            if not fmts:
                raise CaptureError("Драйвер не сообщил ни одного формата захвата")
            chosen_fmt = fmts[0]
        pixfmt = chosen_fmt["pixelformat"]
        fmt_name = chosen_fmt["name"]

        # Выбор размера кадра
        sizes = chosen_fmt.get("sizes") or []
        want = requested_res
        target_w = target_h = None
        if sizes:
            if sizes[0][0] == "stepwise":
                _, minw, maxw, stepw, minh, maxh, steph = sizes[0]
                if want is None:
                    # max, но не выше UXGA (руководство ELPDC11)
                    target_w = min(maxw, max_auto_res[0])
                    target_h = min(maxh, max_auto_res[1])
                elif want == "max":
                    target_w, target_h = maxw, maxh
                else:
                    target_w, target_h = want
                stepw = max(1, stepw)
                steph = max(1, steph)
                target_w = max(minw, min(maxw, target_w))
                target_h = max(minh, min(maxh, target_h))
                target_w = minw + ((target_w - minw) // stepw) * stepw
                target_h = minh + ((target_h - minh) // steph) * steph
            else:
                discrete = [(sz[1], sz[2]) for sz in sizes if sz[0] == "discrete"]
                if not discrete:
                    discrete = [(1600, 1200)]
                if want is None:
                    capped = [wh for wh in discrete
                              if wh[0] <= max_auto_res[0] and wh[1] <= max_auto_res[1]]
                    pool = capped if capped else discrete
                    target_w, target_h = max(pool, key=lambda wh: (wh[0] * wh[1], wh[0]))
                elif want == "max":
                    target_w, target_h = max(discrete, key=lambda wh: (wh[0] * wh[1], wh[0]))
                else:
                    exact = [wh for wh in discrete if wh == tuple(want)]
                    if exact:
                        target_w, target_h = exact[0]
                    else:
                        # ближайший по площади (при равенстве — по ширине)
                        rw, rh = want
                        target_w, target_h = min(
                            discrete,
                            key=lambda wh: (abs(wh[0] * wh[1] - rw * rh),
                                            abs(wh[0] - rw), abs(wh[1] - rh)))
        else:
            if want is None or want == "max":
                cur = self._g_fmt()
                target_w, target_h = cur["width"], cur["height"]
                if want is None:
                    target_w = min(target_w, max_auto_res[0])
                    target_h = min(target_h, max_auto_res[1])
                pixfmt = cur["pixelformat"]
                fmt_name = fourcc_name(pixfmt)
            else:
                target_w, target_h = want

        if not target_w or not target_h:
            raise CaptureError("Не удалось определить разрешение камеры")

        # Устанавливаем формат
        got = self._s_fmt(int(target_w), int(target_h), int(pixfmt))
        self.actual["width"] = got["width"]
        self.actual["height"] = got["height"]
        self.actual["pixelformat"] = got["pixelformat"]
        self.actual["fourcc"] = fourcc_name(got["pixelformat"])
        self.actual["format_human"] = fourcc_human(got["pixelformat"])
        self.actual["bytesperline"] = got["bytesperline"]
        self.actual["sizeimage"] = got["sizeimage"]

        # Кадровый интервал: выбираем из поддерживаемых
        ivals = enum_frame_intervals(self.fd, got["pixelformat"],
                                     got["width"], got["height"])
        chosen_fps = None
        if ivals:
            cand = [(interval_to_fps(n, d), n, d) for n, d in ivals]
            cand = [c for c in cand if c[0] > 0]
            if cand:
                if requested_fps and requested_fps > 0:
                    le = [c for c in cand if c[0] <= requested_fps + 0.01]
                    chosen = max(le, key=lambda c: c[0]) if le else min(
                        cand, key=lambda c: abs(c[0] - requested_fps))
                else:
                    chosen = max(cand, key=lambda c: c[0])
                chosen_fps = chosen[0]
        actual_parm_fps = None
        if chosen_fps:
            actual_parm_fps = self._set_parm(chosen_fps)
        if actual_parm_fps is None:
            actual_parm_fps = self._get_parm()
        self.actual["fps_target"] = chosen_fps
        self.actual["fps_driver"] = actual_parm_fps

        # итоговая проверка формата после S_FMT
        if self.actual["fourcc"] not in ("MJPG", "JPEG", "YUYV", "UYVY"):
            raise CaptureError(
                "Камера выдала неподдерживаемый формат %s (%s)" % (
                    self.actual["fourcc"], self.actual["format_human"]))

    def _setup_buffers(self):
        req = V4L2RequestBuffers()
        req.count = self.count
        req.type = V4L2_BUF_TYPE_VIDEO_CAPTURE
        req.memory = V4L2_MEMORY_MMAP
        xioctl(self.fd, VIDIOC_REQBUFS, req)
        if req.count < 1:
            raise CaptureError("Драйвер не выделил V4L2-буферы (REQBUFS)")
        self.count = int(req.count)
        import mmap as _mmap
        for i in range(self.count):
            buf = V4L2Buffer()
            buf.type = V4L2_BUF_TYPE_VIDEO_CAPTURE
            buf.memory = V4L2_MEMORY_MMAP
            buf.index = i
            xioctl(self.fd, VIDIOC_QUERYBUF, buf)
            if not buf.length:
                raise CaptureError("QUERYBUF вернул нулевую длину буфера")
            mm = _mmap.mmap(self.fd, buf.length, _mmap.MAP_SHARED,
                            _mmap.PROT_READ | _mmap.PROT_WRITE, offset=int(buf.m))
            self.mmap_buffers.append((mm, int(buf.length)))
            q = V4L2Buffer()
            q.type = V4L2_BUF_TYPE_VIDEO_CAPTURE
            q.memory = V4L2_MEMORY_MMAP
            q.index = i
            xioctl(self.fd, VIDIOC_QBUF, q)
        t = c_int(V4L2_BUF_TYPE_VIDEO_CAPTURE)
        xioctl(self.fd, VIDIOC_STREAMON, t)
        self.streaming = True

    def read_frame(self, timeout=0.25):
        if self.fd is None:
            return None
        try:
            r, _, _ = select.select([self.fd], [], [], timeout)
        except (OSError, ValueError):
            return None
        if not r:
            return None
        buf = V4L2Buffer()
        buf.type = V4L2_BUF_TYPE_VIDEO_CAPTURE
        buf.memory = V4L2_MEMORY_MMAP
        try:
            xioctl(self.fd, VIDIOC_DQBUF, buf)
        except OSError as exc:
            if exc.errno in (errno.EAGAIN, errno.EINTR):
                return None
            raise
        idx = int(buf.index)
        if idx >= len(self.mmap_buffers):
            raise CaptureError("DQBUF вернул некорректный индекс буфера")
        mm, length = self.mmap_buffers[idx]
        used = int(buf.bytesused) or length
        if used > length:
            used = length
        data = mm[:used]
        # сразу возвращаем буфер в очередь
        q = V4L2Buffer()
        q.type = V4L2_BUF_TYPE_VIDEO_CAPTURE
        q.memory = V4L2_MEMORY_MMAP
        q.index = idx
        try:
            xioctl(self.fd, VIDIOC_QBUF, q)
        except OSError:
            pass
        return data

    def close(self):
        if self.fd is not None:
            if self.streaming:
                try:
                    t = c_int(V4L2_BUF_TYPE_VIDEO_CAPTURE)
                    xioctl(self.fd, VIDIOC_STREAMOFF, t)
                except OSError:
                    pass
                self.streaming = False
            for mm, _ in self.mmap_buffers:
                try:
                    mm.close()
                except Exception:
                    pass
            self.mmap_buffers = []
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = None


# ---------------------------------------------------------------------------
# Декодирование кадров
# ---------------------------------------------------------------------------
class FrameDecoder:
    def __init__(self):
        # GTK/GdkPixbuf/Pango нужны только для GUI и JPEG
        import gi
        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf, GLib
        self.GdkPixbuf = GdkPixbuf
        self.GLib = GLib
        self.sws = None
        self._sws_cache = {}
        self._init_swscale()

    def _init_swscale(self):
        try:
            lib = CDLL("libswscale.so")
            lib.sws_getContext.argtypes = [c_int, c_int, c_int, c_int, c_int,
                                           c_int, c_int, c_void_p, c_void_p, c_void_p]
            lib.sws_getContext.restype = c_void_p
            lib.sws_scale.argtypes = [c_void_p,
                                      POINTER(POINTER(c_uint8)), POINTER(c_int),
                                      c_int, c_int,
                                      POINTER(POINTER(c_uint8)), POINTER(c_int)]
            lib.sws_scale.restype = c_int
            lib.sws_freeContext.argtypes = [c_void_p]
            lib.sws_freeContext.restype = None
            self.sws = lib
        except Exception:
            self.sws = None

    def close(self):
        if self.sws:
            for ctx in self._sws_cache.values():
                if ctx:
                    self.sws.sws_freeContext(ctx)
            self._sws_cache.clear()

    def decode(self, data, pixfmt, width, height):
        fmt = fourcc_name(pixfmt) if isinstance(pixfmt, int) else str(pixfmt)
        if fmt in ("MJPG", "JPEG"):
            return self._decode_jpeg(data)
        if fmt in ("YUYV", "UYVY"):
            rgba = self._yuyv_to_rgba(data, width, height, fmt)
            return self.GdkPixbuf.Pixbuf.new_from_bytes(
                self.GLib.Bytes.new(rgba), self.GdkPixbuf.Colorspace.RGB,
                True, 8, width, height, width * 4)
        raise ValueError("Неподдерживаемый формат кадра: %s" % fmt)

    def _decode_jpeg(self, data):
        loader = self.GdkPixbuf.PixbufLoader.new_with_type("jpeg")
        loader.write(data)
        loader.close()
        pix = loader.get_pixbuf()
        if pix is None:
            raise ValueError("GdkPixbuf не смог декодировать JPEG-кадр")
        return pix

    def _yuyv_to_rgba(self, data, w, h, fmt):
        need = w * h * 2
        if len(data) < need:
            raise ValueError("Короткий кадр %s: %d < %d" % (fmt, len(data), need))
        # 1 = AV_PIX_FMT_YUYV422, 15 = AV_PIX_FMT_UYVY422, 26 = AV_PIX_FMT_RGBA
        src_fmt = 1 if fmt == "YUYV" else 15
        if self.sws is not None:
            ok = self._yuyv_swscale(data, w, h, src_fmt)
            if ok is not None:
                return ok
        return self._yuyv_python(data, w, h, fmt)

    def _yuyv_swscale(self, data, w, h, src_fmt):
        key = (w, h, src_fmt)
        ctx = self._sws_cache.get(key)
        if ctx is None:
            ctx = self.sws.sws_getContext(w, h, src_fmt, w, h, 26,
                                          1, None, None, None)  # SWS_FAST_BILINEAR
            if not ctx:
                return None
            self._sws_cache[key] = ctx
        src_arr = (c_uint8 * len(data)).from_buffer_copy(data)
        out = bytearray(w * h * 4)
        dst_arr = (c_uint8 * len(out)).from_buffer(out)
        src_planes = (POINTER(c_uint8) * 4)()
        dst_planes = (POINTER(c_uint8) * 4)()
        src_planes[0] = cast(src_arr, POINTER(c_uint8))
        dst_planes[0] = cast(dst_arr, POINTER(c_uint8))
        src_stride = (c_int * 4)(w * 2, 0, 0, 0)
        dst_stride = (c_int * 4)(w * 4, 0, 0, 0)
        try:
            ret = self.sws.sws_scale(ctx, src_planes, src_stride, 0, h,
                                     dst_planes, dst_stride)
        except Exception:
            return None
        if ret < 0:
            return None
        return bytes(out)

    @staticmethod
    def _yuyv_python(data, w, h, fmt):
        # Медленный резервный конвертер (на случай отсутствия libswscale)
        out = bytearray(w * h * 4)
        src = data
        if fmt == "UYVY":
            off_uv = 0   # U Y0 V Y1
        else:
            off_uv = 1   # Y0 U Y1 V
        for y in range(h):
            si = y * w * 2
            di = y * w * 4
            for x in range(0, w, 2):
                y0 = src[si]
                y1 = src[si + 2]
                u = src[si + off_uv] - 128
                v = src[si + off_uv + 2] - 128
                c0 = (y0 << 16) + 91881 * v
                c1 = (y0 << 16) - 22554 * u - 46802 * v
                c2 = (y0 << 16) + 116130 * u
                # clamp
                r0 = c0 >> 16
                g0 = c1 >> 16
                b0 = c2 >> 16
                r0 = 0 if r0 < 0 else (255 if r0 > 255 else r0)
                g0 = 0 if g0 < 0 else (255 if g0 > 255 else g0)
                b0 = 0 if b0 < 0 else (255 if b0 > 255 else b0)
                out[di] = r0
                out[di + 1] = g0
                out[di + 2] = b0
                out[di + 3] = 255
                c0 = (y1 << 16) + 91881 * v
                c1 = (y1 << 16) - 22554 * u - 46802 * v
                c2 = (y1 << 16) + 116130 * u
                r1 = c0 >> 16
                g1 = c1 >> 16
                b1 = c2 >> 16
                r1 = 0 if r1 < 0 else (255 if r1 > 255 else r1)
                g1 = 0 if g1 < 0 else (255 if g1 > 255 else g1)
                b1 = 0 if b1 < 0 else (255 if b1 > 255 else b1)
                out[di + 4] = r1
                out[di + 5] = g1
                out[di + 6] = b1
                out[di + 7] = 255
                si += 4
                di += 8
        return bytes(out)


# ---------------------------------------------------------------------------
# Фоновый захват
# ---------------------------------------------------------------------------
class CaptureWorker(threading.Thread):
    def __init__(self, device, prefer_format, requested_res, requested_fps):
        super().__init__(daemon=True)
        self.device = device
        self._cfg_lock = threading.Lock()
        self._cfg = (prefer_format, requested_res, requested_fps)
        self._pending = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self.latest = None          # dict: pixbuf, pixfmt, width, height, raw, raw_fmt
        self.actual = {}
        self.error = None
        self.frames = 0
        self.fps = 0.0
        self._frame_times = deque(maxlen=40)

    def request_restart(self, prefer_format=None, requested_res=None, fps=None):
        with self._cfg_lock:
            old = self._pending or self._cfg
            self._pending = (
                prefer_format if prefer_format is not None else old[0],
                requested_res if requested_res is not None else old[1],
                fps if fps is not None else old[2],
            )

    def stop(self):
        self._stop.set()

    def _publish_error(self, msg):
        with self._lock:
            self.error = msg
            self.actual = {}
            self.latest = None
            self.fps = 0.0
            self._frame_times.clear()

    def run(self):
        decoder = None
        cap = None
        try:
            decoder = FrameDecoder()
        except Exception as exc:
            self._publish_error("Не удалось загрузить GTK/GdkPixbuf: %s" % exc)
            return

        cfg = self._cfg
        try:
            while not self._stop.is_set():
                with self._cfg_lock:
                    if self._pending is not None:
                        cfg = self._pending
                        self._pending = None
                prefer, res, fps = cfg
                try:
                    cap = V4L2Capture(self.device, prefer, res, fps)
                except Exception as exc:
                    cap = None
                    self._publish_error(str(exc))
                    # ждём или смена настроек / остановка
                    for _ in range(10):
                        if self._stop.is_set():
                            break
                        with self._cfg_lock:
                            if self._pending is not None:
                                break
                        time.sleep(0.1)
                    continue

                with self._lock:
                    self.error = None
                    self.actual = dict(cap.actual)
                    self.actual.update({
                        "card": cap.card, "driver": cap.driver,
                        "bus": cap.bus, "vid": cap.vid, "pid": cap.pid,
                        "device": self.device,
                    })
                    self.latest = None
                    self.frames = 0
                    self.fps = 0.0
                    self._frame_times.clear()

                restart = False
                while not self._stop.is_set() and not restart:
                    with self._cfg_lock:
                        if self._pending is not None:
                            restart = True
                            break
                    try:
                        data = cap.read_frame(timeout=0.2)
                    except Exception as exc:
                        self._publish_error("Ошибка чтения кадров: %s" % exc)
                        restart = True
                        break
                    if data is None:
                        continue
                    a = cap.actual
                    w, h = a["width"], a["height"]
                    pixfmt = a["fourcc"]
                    try:
                        pix = decoder.decode(data, pixfmt, w, h)
                    except Exception as exc:
                        # битый кадр — пропускаем, но сообщаем
                        with self._lock:
                            self.error = "Декодирование кадра: %s" % exc
                        continue
                    now = time.monotonic()
                    raw_fmt = pixfmt if pixfmt in ("MJPG", "JPEG") else None
                    frame = {
                        "pixbuf": pix,
                        "pixfmt": pixfmt,
                        "width": pix.get_width(),
                        "height": pix.get_height(),
                        "raw": data if raw_fmt else None,
                        "raw_fmt": raw_fmt,
                        "time": now,
                    }
                    with self._lock:
                        self.latest = frame
                        self.error = None
                        self.frames += 1
                        self._frame_times.append(now)
                        if len(self._frame_times) >= 2:
                            dt = self._frame_times[-1] - self._frame_times[0]
                            if dt > 0:
                                self.fps = (len(self._frame_times) - 1) / dt
                if cap is not None:
                    cap.close()
                    cap = None
        finally:
            if cap is not None:
                cap.close()
            if decoder is not None:
                decoder.close()


class TestPatternWorker(threading.Thread):
    """Синтетический источник для проверки GUI без камеры."""

    def __init__(self, width=640, height=480, prefer_format="auto", requested_res=None,
                 requested_fps=30.0):
        super().__init__(daemon=True)
        self.width = int(width)
        self.height = int(height)
        self._cfg_lock = threading.Lock()
        self._pending = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self.latest = None
        self.actual = {
            "width": self.width, "height": self.height,
            "pixelformat": str_to_fourcc("RGB3"), "fourcc": "RGB3",
            "format_human": "TEST", "card": "TEST PATTERN (камера не используется)",
            "driver": "synthetic", "bus": "-", "vid": None, "pid": None,
            "device": "test", "fps_driver": float(requested_fps or 30),
        }
        self.error = None
        self.frames = 0
        self.fps = 0.0
        self._frame_times = deque(maxlen=40)

    def request_restart(self, prefer_format=None, requested_res=None, fps=None):
        with self._cfg_lock:
            self._pending = (prefer_format, requested_res, fps)

    def stop(self):
        self._stop.set()

    def run(self):
        import gi
        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf, GLib
        w, h = self.width, self.height
        colors = [(230, 40, 40), (40, 200, 40), (40, 80, 230), (230, 210, 40),
                  (40, 210, 220), (220, 50, 210), (240, 240, 240)]
        bar_w = max(1, w // len(colors))
        row = bytearray()
        for c in colors:
            row += bytes(c) * (bar_w + 1)
        row = row[:w * 3]
        if len(row) < w * 3:  # if bar_w*len(colors) < w
            row += row[:w * 3 - len(row)]
        base = bytes(row) * h
        frame_no = 0
        t0 = time.monotonic()
        while not self._stop.is_set():
            with self._cfg_lock:
                if self._pending is not None:
                    # разрешение в тестовом режиме не меняем, только сбрасываем заявку
                    self._pending = None
            buf = bytearray(base)
            # движущаяся белая полоса
            x = (frame_no * max(2, w // 120)) % w
            bw = max(4, w // 60)
            for y in range(0, h, 4):
                y0 = y * w * 3
                x0 = y0 + x * 3
                x1 = min(y0 + w * 3, x0 + bw * 3)
                buf[x0:x1] = b"\xff\xff\xff" * ((x1 - x0) // 3)
            pix = GdkPixbuf.Pixbuf.new_from_bytes(
                GLib.Bytes.new(bytes(buf)), GdkPixbuf.Colorspace.RGB, False, 8,
                w, h, w * 3)
            now = time.monotonic()
            with self._lock:
                self.latest = {
                    "pixbuf": pix, "pixfmt": "RGB3", "width": w, "height": h,
                    "raw": None, "raw_fmt": None, "time": now,
                }
                self.frames += 1
                self._frame_times.append(now)
                if len(self._frame_times) >= 2:
                    dt = self._frame_times[-1] - self._frame_times[0]
                    if dt > 0:
                        self.fps = (len(self._frame_times) - 1) / dt
            frame_no += 1
            el = time.monotonic() - t0
            sleep = max(0.0, (frame_no / 30.0) - el)
            self._stop.wait(sleep)


# ---------------------------------------------------------------------------
# GUI (GTK3)
# ---------------------------------------------------------------------------
def run_gui(args, device_info, use_test=False):
    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    gi.require_version("GdkPixbuf", "2.0")
    gi.require_version("Pango", "1.0")
    gi.require_version("PangoCairo", "1.0")
    from gi.repository import Gtk, Gdk, GdkPixbuf, GLib, Pango, PangoCairo

    requested_res = args.resolution

    if use_test:
        w, h = (requested_res if isinstance(requested_res, tuple) else (640, 480))
        # ограничим тестовый режим разумными размерами
        w = max(160, min(int(w), 1920))
        h = max(120, min(int(h), 1200))
        worker = TestPatternWorker(w, h, args.format, requested_res, args.fps)
    else:
        worker = CaptureWorker(device_info["path"], args.format,
                               requested_res, args.fps)

    class App:
        def __init__(self):
            self.window = Gtk.Window(title="ELPDC11 UVC Viewer")
            self.window.set_default_size(1024, 768)
            self.window.connect("delete-event", self.on_delete)
            self.window.connect("key-press-event", self.on_key)
            self.area = Gtk.DrawingArea()
            self.area.set_can_focus(True)
            self.area.connect("draw", self.on_draw)
            self.window.add(self.area)
            self.current = None
            self.current_seq = 0
            self.seen_frames = -1
            self.flash_msg = None
            self.flash_until = 0.0
            self.quit_requested = False
            self.snapshot_dir = args.snapshot_dir or os.getcwd()
            self.actual = {}
            self.error = None
            self.fps = 0.0
            self.frames = 0
            self.test_mode = use_test

        def start(self):
            self.window.show_all()
            self.area.grab_focus()
            worker.start()
            GLib.timeout_add(16, self.tick)

        def on_delete(self, *_):
            self.quit_requested = True
            return False

        def quit(self):
            self.quit_requested = True

        def tick(self):
            with worker._lock:
                latest = worker.latest
                frames = worker.frames
                fps = worker.fps
                actual = dict(worker.actual)
                error = worker.error
            changed = False
            if latest is not None and frames != self.seen_frames:
                self.current = latest
                self.seen_frames = frames
                changed = True
            if actual != self.actual or error != self.error or fps != self.fps:
                self.actual = actual
                self.error = error
                self.fps = fps
                self.frames = frames
                changed = True
            else:
                self.frames = frames
            if self.flash_msg and time.monotonic() > self.flash_until:
                self.flash_msg = None
                changed = True
            if changed:
                self.area.queue_draw()
            if self.quit_requested:
                worker.stop()
                worker.join(timeout=2.0)
                Gtk.main_quit()
                return False
            return True

        def on_key(self, widget, event):
            from gi.repository import Gdk as _Gdk
            key = event.keyval
            name = _Gdk.keyval_name(key) or ""
            kl = name.lower()
            if kl in ("q", "escape"):
                self.quit_requested = True
                return True
            if kl in ("f", "f11"):
                if self.window.get_window() and self.window.get_window().get_state() & _Gdk.WindowState.FULLSCREEN:
                    self.window.unfullscreen()
                else:
                    self.window.fullscreen()
                return True
            if kl == "s":
                self.save_snapshot()
                return True
            if kl == "r" and not self.test_mode:
                self.flash("Переоткрытие устройства...")
                worker.request_restart()
                self.area.queue_draw()
                return True
            if kl == "m":
                if self.test_mode:
                    return True
                cur = (self.actual.get("fourcc") or "").upper()
                new_pref = "yuyv" if cur in ("MJPG", "JPEG") else "mjpg"
                self.flash("Формат: %s..." % new_pref.upper())
                worker.request_restart(prefer_format=new_pref, requested_res=None)
                self.area.queue_draw()
                return True
            if kl in ("1", "2", "3", "4", "5", "6") and not self.test_mode:
                preset = PRESET_ORDER[int(kl) - 1]
                res = RES_PRESETS[preset]
                self.flash("Разрешение %s (%dx%d)..." % (preset.upper(), res[0], res[1]))
                worker.request_restart(requested_res=res)
                self.area.queue_draw()
                return True
            return False

        def flash(self, text):
            self.flash_msg = text
            self.flash_until = time.monotonic() + 3.0

        def save_snapshot(self):
            cur = self.current
            if cur is None:
                self.flash("Нет кадра для сохранения")
                self.area.queue_draw()
                return
            try:
                os.makedirs(self.snapshot_dir, exist_ok=True)
            except OSError:
                pass
            ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
            try:
                if cur.get("raw") and cur.get("raw_fmt") in ("MJPG", "JPEG"):
                    path = os.path.join(self.snapshot_dir, "elpdc11_%s.jpg" % ts)
                    with open(path, "wb") as f:
                        f.write(cur["raw"])
                else:
                    path = os.path.join(self.snapshot_dir, "elpdc11_%s.png" % ts)
                    cur["pixbuf"].savev(path, "png", [], [])
                self.flash("Снимок сохранён: %s" % path)
            except Exception as exc:
                self.flash("Ошибка сохранения: %s" % exc)
            self.area.queue_draw()

        def draw_text(self, cr, text, x, y, font="Sans 10", rgba=(1, 1, 1, 1)):
            layout = PangoCairo.create_layout(cr)
            desc = Pango.FontDescription.from_string(font)
            layout.set_font_description(desc)
            layout.set_text(text, -1)
            cr.set_source_rgba(*rgba)
            cr.move_to(x, y)
            PangoCairo.show_layout(cr, layout)
            return layout.get_pixel_size()

        def on_draw(self, widget, cr):
            w = widget.get_allocated_width()
            h = widget.get_allocated_height()
            cr.set_source_rgb(0.04, 0.04, 0.05)
            cr.paint()

            cur = self.current
            err = self.error
            info = self.actual or {}
            if err:
                # сообщение об ошибке/ожидании камеры
                lines = [
                    "Нет видеопотока",
                    "",
                    str(err),
                    "",
                    "Проверьте кабель USB Type-B и на камере:",
                    "Menu -> Function -> USB Mode -> Application",
                    "Список устройств: %s --list" % os.path.basename(sys.argv[0]),
                    "Проверка окна без камеры: %s --test-pattern" % os.path.basename(sys.argv[0]),
                ]
                y = max(40, h // 2 - len(lines) * 12)
                for i, line in enumerate(lines):
                    font = "Sans Bold 14" if i == 0 else "Sans 10"
                    col = (1.0, 0.55, 0.45, 1.0) if i == 0 else (0.88, 0.88, 0.9, 1.0)
                    self.draw_text(cr, line, 30, y + i * 25, font, col)
                return False

            if cur is not None:
                pix = cur["pixbuf"]
                pw, ph = pix.get_width(), pix.get_height()
                scale = min(float(w) / pw, float(h) / ph)
                dw, dh = pw * scale, ph * scale
                ox, oy = (w - dw) / 2.0, (h - dh) / 2.0
                cr.save()
                cr.translate(ox, oy)
                cr.scale(scale, scale)
                Gdk.cairo_set_source_pixbuf(cr, pix, 0, 0)
                cr.get_source().set_filter(2)  # CAIRO_FILTER_BEST
                cr.paint()
                cr.restore()
            else:
                self.draw_text(cr, "Ожидание первого кадра...", 30, 40,
                               "Sans 12", (0.9, 0.9, 0.9, 1.0))

            # Нижняя строка статуса
            usb = ""
            if info.get("vid") and info.get("pid"):
                usb = " [%s:%s]" % (info["vid"], info["pid"])
            devline = "%s%s%s" % (
                info.get("device", ""), usb,
                (" " + KNOWN_EPSON_IDS.get(info.get("pid"), "")) if info.get("vid") == EPSON_VID else "")
            fmt = info.get("fourcc") or info.get("format_human") or "-"
            ww = info.get("width")
            hh = info.get("height")
            res_line = "%s %sx%s" % (
                {"MJPG": "MJPEG", "YUYV": "YUY2"}.get(fmt, fmt),
                ww if ww else "?", hh if hh else "?")
            if self.test_mode:
                res_line = "TEST %sx%s" % (ww or "?", hh or "?")
            fps = self.fps
            line1 = "%s | %s | %.1f fps | %s" % (
                devline.strip() or info.get("card", ""), res_line, fps,
                info.get("card", ""))
            line2 = "1-6 QVGA..UXGA | M MJPEG/YUY2 | S снимок | F полный экран | R переоткрыть | Q выход"
            box_h = 58 if not self.flash_msg else 82
            cr.set_source_rgba(0.0, 0.0, 0.0, 0.62)
            cr.rectangle(0, h - box_h, w, box_h)
            cr.fill()
            self.draw_text(cr, line1, 12, h - box_h + 6, "Sans 9", (1, 1, 1, 1))
            self.draw_text(cr, line2, 12, h - box_h + 28, "Sans 8", (0.85, 0.9, 0.95, 0.95))
            if self.flash_msg:
                self.draw_text(cr, self.flash_msg, 12, h - box_h + 52,
                               "Sans Bold 9", (1.0, 0.9, 0.35, 1.0))
            return False

    app = App()
    app.start()
    # если камера не открылась, окно всё равно показывает диагностику;
    # worker пытается переоткрыть её каждую секунду
    Gtk.main()
    worker.stop()
    try:
        worker.join(timeout=2.0)
    except Exception:
        pass
    return 0


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------
def build_parser():
    p = argparse.ArgumentParser(
        description="Просмотр изображения с Epson ELPDC11 через V4L2/UVC "
                    "(по результатам реверса драйверов Epson).",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Примеры:\n"
            "  %(prog)s\n"
            "  %(prog)s --list\n"
            "  %(prog)s --resolution 1280x1024 --format mjpg\n"
            "  %(prog)s --device /dev/video0\n"
            "  %(prog)s --test-pattern\n\n"
            "В окне: 1-6 = QVGA/VGA/SVGA/XGA/SXGA/UXGA, M = MJPEG/YUYV,\n"
            "S = снимок, F = полный экран, R = переоткрыть, Q/Esc = выход."
        ))
    p.add_argument("--device", "-d", help="устройство V4L2 (по умолчанию: авто, приоритет 04b8:0f01)")
    p.add_argument("--format", "-f", choices=["auto", "mjpg", "mjpeg", "yuyv", "yuy2"],
                   default="auto", help="предпочитаемый формат (по умолчанию auto = MJPEG, затем YUY2)")
    p.add_argument("--resolution", "-r", type=parse_resolution_arg, default=None,
                   metavar="RES",
                   help="разрешение: auto, max, 1280x1024 или пресет qvga/vga/svga/xga/sxga/uxga (по умолчанию auto = до UXGA)")
    p.add_argument("--fps", type=float, default=30.0,
                   help="желаемый fps (0 = максимальный; по умолчанию 30)")
    p.add_argument("--list", "-l", action="store_true",
                   help="показать /dev/video*, форматы, разрешения и fps, затем выйти")
    p.add_argument("--test-pattern", action="store_true",
                   help="показать синтетическую картинку (проверка GUI без камеры)")
    p.add_argument("--snapshot-dir", default=None,
                   help="каталог для снимков (по умолчанию текущий; клавиша S)")
    return p


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.list:
        return list_devices(show_formats=True)

    if args.test_pattern:
        return run_gui(args, None, use_test=True)

    try:
        device_path, info = pick_device(args.device)
    except RuntimeError as exc:
        print("ОШИБКА: %s" % exc, file=sys.stderr)
        return 2
    # если выбран не ELPDC11 — не падаем, но покажем предупреждение
    if not (info.get("vid") == EPSON_VID and info.get("pid") == ELPDC11_PID):
        print("Предупреждение: выбран %s (%s:%s), а не Epson ELPDC11 (04b8:0f01)." % (
            device_path, info.get("vid") or "?", info.get("pid") or "?"), file=sys.stderr)
    try:
        return run_gui(args, info, use_test=False)
    except Exception as exc:
        print("ОШИБКА GUI: %s" % exc, file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
