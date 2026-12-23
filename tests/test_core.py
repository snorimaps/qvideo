# -*- coding: utf-8 -*-
# Author: Srikanth Nori
# GeoVista Technologies - geovista[dot]in
"""Unit tests for core pure-Python modules (runnable without QGIS)."""

import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from qpano.core.mp4_meta import parse_mp4_metadata
from qpano.core.gpx_track import GpxTrack
from qpano.core.sync_engine import SyncEngine, SyncMode
from qpano.core.playlist import create_playlist_item

SAMPLE_DIR = os.path.join(ROOT, "test", "Sample_Test")
SAMPLE_MP4 = os.path.join(SAMPLE_DIR, "VID_20261027_163839_00_010.mp4")
SAMPLE_GPX = os.path.join(SAMPLE_DIR, "VID_20261027_163839_00_010.gpx")


class TestSampleData(unittest.TestCase):
    def test_mp4_metadata(self):
        self.assertTrue(os.path.isfile(SAMPLE_MP4))
        meta = parse_mp4_metadata(SAMPLE_MP4)
        self.assertEqual(meta.width, 3840)
        self.assertEqual(meta.height, 1920)
        self.assertAlmostEqual(meta.duration_sec, 146.18, delta=0.5)
        self.assertIsNotNone(meta.creation_time)
        self.assertEqual(meta.creation_time.strftime("%Y-%m-%dT%H:%M:%SZ"), "2026-10-27T11:08:30Z")
        self.assertTrue(meta.is_likely_360)

    def test_gpx_track(self):
        self.assertTrue(os.path.isfile(SAMPLE_GPX))
        track = GpxTrack.from_file(SAMPLE_GPX)
        self.assertFalse(track.is_empty)
        self.assertTrue(track.has_timestamps)
        self.assertAlmostEqual(track.duration_sec, 148.0, delta=1.0)
        pt, in_range = track.interpolate_at_elapsed(15.0)
        self.assertTrue(in_range)
        self.assertIsNotNone(pt)
        self.assertAlmostEqual(pt.lat, 31.503, delta=0.01)
        # Nearest lookup round-trip
        elapsed, dist = track.nearest_elapsed_for_latlon(pt.lat, pt.lon)
        self.assertLess(dist, 2.0)
        self.assertAlmostEqual(elapsed, 15.0, delta=0.5)

    def test_sync_engine_mismatch_detection(self):
        item = create_playlist_item(SAMPLE_MP4, SAMPLE_GPX, mode=SyncMode.MATCH_START)
        self.assertTrue(item.sync.has_significant_mismatch())
        self.assertAlmostEqual(item.sync.start_mismatch_sec, 37.0, delta=1.0)
        summary = item.sync.mismatch_summary()
        self.assertIn("37.0s", summary)

        # Switching to MATCH_UTC yields out-of-range at video t=0
        item.sync.mode = SyncMode.MATCH_UTC
        _, in_range_0 = item.sync.video_ms_to_track_point(0)
        self.assertFalse(in_range_0)
        pt_60, in_range_60 = item.sync.video_ms_to_track_point(60_000)
        self.assertTrue(in_range_60)
        self.assertIsNotNone(pt_60)

        # Manual offset adjusts conversion symmetrically
        item.sync.manual_offset_sec = 5.0
        ms = item.sync.track_elapsed_to_video_ms(28.0)
        self.assertAlmostEqual(ms, 60_000, delta=50)

    def test_first_motion_and_sidecar(self):
        from qpano.core.playlist import save_sidecar, load_sidecar, sidecar_path
        item = create_playlist_item(SAMPLE_MP4, SAMPLE_GPX, mode=SyncMode.MATCH_START)
        motion = item.track.first_motion_elapsed(1.0)
        self.assertIsNotNone(motion)
        # In sample GPX, speed jumps above 1.0 m/s around 13s after track start
        self.assertAlmostEqual(motion, 13.0, delta=2.0)

        # Save, reload, and clean up sidecar file
        item.sync.manual_offset_sec = -12.34
        self.assertTrue(save_sidecar(item))
        sc = sidecar_path(SAMPLE_MP4)
        try:
            loaded = load_sidecar(SAMPLE_MP4)
            self.assertIsNotNone(loaded)
            self.assertAlmostEqual(loaded["manual_offset_sec"], -12.34, delta=0.001)
            reloaded = create_playlist_item(SAMPLE_MP4, SAMPLE_GPX)
            self.assertTrue(reloaded.mismatch_acknowledged)
            self.assertAlmostEqual(reloaded.sync.manual_offset_sec, -12.34, delta=0.001)
        finally:
            if os.path.isfile(sc):
                os.remove(sc)


if __name__ == "__main__":
    unittest.main()
