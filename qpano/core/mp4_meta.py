# -*- coding: utf-8 -*-
# Author: Srikanth Nori
# GeoVista Technologies - geovista[dot]in
"""Pure-Python ISO BMFF (MP4) metadata parser.

Seeks through top-level MP4 boxes without reading ``mdat`` payload bytes so
multi-gigabyte 4K/8K videos are inspected in milliseconds with zero external
dependencies.
"""

from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
import struct
from typing import BinaryIO, Optional


# MP4 epoch starts at 1904-01-01 00:00:00 UTC
_MP4_EPOCH = datetime(1904, 1, 1, tzinfo=timezone.utc)

# Container boxes that hold child boxes we want to recurse into
_CONTAINER_BOXES = {
    b"moov", b"trak", b"mdia", b"minf", b"stbl", b"udta", b"meta",
    b"stsd", b"avc1", b"avc3", b"hev1", b"hvc1", b"mp4v", b"vp09", b"av01",
}

# Spherical Video RFC v1 UUID (XMP GSpherical XML)
_SPHERICAL_V1_UUID = bytes.fromhex("ffcc8263f8554a938814587a02521fdd")


@dataclass
class Mp4Metadata:
    """Extracted metadata from an MP4 file."""

    path: str
    duration_sec: Optional[float] = None
    creation_time: Optional[datetime] = None  # UTC
    width: Optional[int] = None
    height: Optional[int] = None
    fps: Optional[float] = None
    is_spherical: bool = False
    projection: str = "unknown"  # "equirectangular", "cubemap", or "unknown"
    stereo_mode: str = "mono"

    @property
    def is_likely_360(self) -> bool:
        """True if explicit spherical metadata exists or aspect is 2:1."""
        if self.is_spherical:
            return True
        if self.width and self.height and self.height > 0:
            ratio = self.width / float(self.height)
            if 1.98 <= ratio <= 2.02 and self.width >= 1920:
                return True
        return False


def _read_box_header(f: BinaryIO, end: int):
    """Read an ISO BMFF box header at the current file offset.

    Returns ``(box_type, payload_start, box_end)`` or ``None`` at EOF.
    """
    pos = f.tell()
    if pos + 8 > end:
        return None
    header = f.read(8)
    if len(header) < 8:
        return None
    size, box_type = struct.unpack(">I4s", header)
    header_size = 8
    if size == 1:
        if pos + 16 > end:
            return None
        ext = f.read(8)
        if len(ext) < 8:
            return None
        size = struct.unpack(">Q", ext)[0]
        header_size = 16
    elif size == 0:
        size = end - pos
    if size < header_size:
        return None
    box_end = min(pos + size, end)
    return box_type, pos + header_size, box_end


def _parse_mvhd(f: BinaryIO, payload_start: int, box_end: int, meta: Mp4Metadata) -> None:
    """Parse movie header box for UTC creation_time and duration."""
    f.seek(payload_start)
    if box_end - payload_start < 20:
        return
    version_flags = f.read(4)
    version = version_flags[0]
    if version == 1:
        data = f.read(28)
        if len(data) < 28:
            return
        creation, _mod, timescale, duration = struct.unpack(">QQIQ", data)
    else:
        data = f.read(16)
        if len(data) < 16:
            return
        creation, _mod, timescale, duration = struct.unpack(">IIII", data)

    if creation > 0:
        try:
            meta.creation_time = _MP4_EPOCH + timedelta(seconds=creation)
        except OverflowError:
            pass
    if timescale > 0 and duration > 0:
        meta.duration_sec = duration / float(timescale)


def _parse_tkhd(f: BinaryIO, payload_start: int, box_end: int, meta: Mp4Metadata) -> None:
    """Parse track header box to extract video display dimensions."""
    f.seek(payload_start)
    size = box_end - payload_start
    if size < 84:
        return
    version = f.read(1)[0]
    offset_from_payload = 88 if version == 1 else 76
    if size < offset_from_payload + 8:
        return
    f.seek(payload_start + offset_from_payload)
    w_fixed, h_fixed = struct.unpack(">II", f.read(8))
    width = w_fixed >> 16
    height = h_fixed >> 16
    if width > 0 and height > 0:
        # Keep largest video track dimensions
        if meta.width is None or (width * height) > (meta.width * (meta.height or 0)):
            meta.width = width
            meta.height = height


def _parse_uuid(f: BinaryIO, payload_start: int, box_end: int, meta: Mp4Metadata) -> None:
    """Parse Google Spherical Video v1 UUID box (GSpherical XMP XML)."""
    if box_end - payload_start < 16:
        return
    f.seek(payload_start)
    uuid_bytes = f.read(16)
    if uuid_bytes != _SPHERICAL_V1_UUID:
        return
    xml_len = min(box_end - (payload_start + 16), 65536)
    raw = f.read(xml_len)
    text = raw.decode("utf-8", errors="ignore").lower()
    if "gspherical:spherical" in text and "true" in text:
        meta.is_spherical = True
    if "equirectangular" in text:
        meta.is_spherical = True
        meta.projection = "equirectangular"
    elif "cubemap" in text:
        meta.is_spherical = True
        meta.projection = "cubemap"
    if "top-bottom" in text:
        meta.stereo_mode = "top-bottom"
    elif "left-right" in text:
        meta.stereo_mode = "left-right"


def _parse_st3d(f: BinaryIO, payload_start: int, box_end: int, meta: Mp4Metadata) -> None:
    """Parse Spherical Video v2 stereoscopic box."""
    if box_end - payload_start < 5:
        return
    f.seek(payload_start + 4)
    mode = f.read(1)[0]
    mapping = {0: "mono", 1: "top-bottom", 2: "left-right"}
    meta.stereo_mode = mapping.get(mode, "mono")


def _parse_sv3d(f: BinaryIO, payload_start: int, box_end: int, meta: Mp4Metadata) -> None:
    """Parse Spherical Video v2 projection box (equi / cbmp)."""
    meta.is_spherical = True
    f.seek(payload_start)
    while f.tell() < box_end:
        hdr = _read_box_header(f, box_end)
        if hdr is None:
            break
        btype, pstart, bend = hdr
        if btype == b"proj":
            _parse_sv3d(f, pstart, bend, meta)
        elif btype == b"equi":
            meta.projection = "equirectangular"
        elif btype == b"cbmp":
            meta.projection = "cubemap"
        f.seek(bend)


def _parse_sample_entry(f: BinaryIO, btype: bytes, payload_start: int, box_end: int, meta: Mp4Metadata) -> None:
    """Descend into a video sample entry box (skipping its fixed header)."""
    # VisualSampleEntry has 78 bytes of fixed fields before child boxes (sv3d, st3d, etc.)
    child_start = payload_start + 78
    if child_start >= box_end:
        return
    f.seek(payload_start + 24)
    if box_end - (payload_start + 24) >= 4:
        w, h = struct.unpack(">HH", f.read(4))
        if w > 0 and h > 0 and (meta.width is None or (w * h) > (meta.width * (meta.height or 0))):
            meta.width = w
            meta.height = h
    _scan_container(f, child_start, box_end, meta)


def _parse_stts(f: BinaryIO, payload_start: int, box_end: int, meta: Mp4Metadata, timescale: Optional[int]) -> None:
    """Estimate FPS from the first video track's decoding time-to-sample box."""
    if not timescale or meta.fps is not None or box_end - payload_start < 16:
        return
    f.seek(payload_start + 4)
    entry_count = struct.unpack(">I", f.read(4))[0]
    if entry_count <= 0:
        return
    total_samples = 0
    total_delta = 0
    for _ in range(min(entry_count, 512)):
        if f.tell() + 8 > box_end:
            break
        cnt, delta = struct.unpack(">II", f.read(8))
        total_samples += cnt
        total_delta += cnt * delta
    if total_samples > 0 and total_delta > 0:
        est = (total_samples * float(timescale)) / float(total_delta)
        if 1.0 <= est <= 240.0:
            meta.fps = est


def _parse_mdhd_timescale(f: BinaryIO, payload_start: int, box_end: int) -> Optional[int]:
    """Read timescale from media header box."""
    if box_end - payload_start < 20:
        return None
    f.seek(payload_start)
    version = f.read(1)[0]
    if version == 1:
        if box_end - payload_start < 24:
            return None
        f.seek(payload_start + 20)
        return struct.unpack(">I", f.read(4))[0]
    f.seek(payload_start + 12)
    return struct.unpack(">I", f.read(4))[0]


def _scan_container(
    f: BinaryIO,
    start: int,
    end: int,
    meta: Mp4Metadata,
    mdhd_timescale: Optional[int] = None,
    is_video_track: bool = False,
) -> None:
    """Recursively scan MP4 container boxes within ``[start, end)``."""
    f.seek(start)
    local_timescale = mdhd_timescale
    local_is_video = is_video_track
    while f.tell() < end:
        hdr = _read_box_header(f, end)
        if hdr is None:
            break
        btype, pstart, bend = hdr
        if btype == b"mvhd":
            _parse_mvhd(f, pstart, bend, meta)
        elif btype == b"tkhd":
            _parse_tkhd(f, pstart, bend, meta)
        elif btype == b"mdhd":
            local_timescale = _parse_mdhd_timescale(f, pstart, bend)
        elif btype == b"hdlr":
            if bend - pstart >= 12:
                f.seek(pstart + 8)
                if f.read(4) == b"vide":
                    local_is_video = True
        elif btype == b"stts":
            if local_is_video:
                _parse_stts(f, pstart, bend, meta, local_timescale)
        elif btype == b"uuid":
            _parse_uuid(f, pstart, bend, meta)
        elif btype == b"st3d":
            _parse_st3d(f, pstart, bend, meta)
        elif btype == b"sv3d":
            _parse_sv3d(f, pstart, bend, meta)
        elif btype == b"stsd":
            # FullBox (4 bytes) + entry_count (4 bytes)
            _scan_container(f, pstart + 8, bend, meta, local_timescale, local_is_video)
        elif btype == b"meta":
            # FullBox (4 bytes) before child boxes (if version/flags present)
            _scan_container(f, pstart + 4, bend, meta, local_timescale, local_is_video)
        elif btype in (b"avc1", b"avc3", b"hev1", b"hvc1", b"mp4v", b"vp09", b"av01"):
            local_is_video = True
            _parse_sample_entry(f, btype, pstart, bend, meta)
        elif btype in _CONTAINER_BOXES:
            _scan_container(f, pstart, bend, meta, local_timescale, local_is_video)
        f.seek(bend)


def parse_mp4_metadata(path: str) -> Mp4Metadata:
    """Parse metadata from an MP4 file without loading media payload bytes."""
    meta = Mp4Metadata(path=path)
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            file_size = f.tell()
            f.seek(0)
            while f.tell() < file_size:
                hdr = _read_box_header(f, file_size)
                if hdr is None:
                    break
                btype, pstart, bend = hdr
                if btype == b"moov":
                    _scan_container(f, pstart, bend, meta)
                elif btype == b"uuid":
                    _parse_uuid(f, pstart, bend, meta)
                f.seek(bend)
    except OSError:
        pass
    return meta
