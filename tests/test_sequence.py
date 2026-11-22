"""SEQ-R7 gap and stray-frame detection against the fixture CSVs and synthetic sequences."""

import csv
import time
from datetime import datetime, timedelta
from itertools import pairwise

import numpy as np
import pytest

from lapse.core.sequence import FrameExposure, GapReport, detect_gaps


def _load(fixtures_dir, name):
    with open(fixtures_dir / "footage" / name / "frames.csv", encoding="utf-8") as f:
        return [
            FrameExposure(
                capture_time=datetime.fromisoformat(row["capture_time"]),
                shutter_s=float(row["shutter_s"]),
                aperture=float(row["aperture"]),
                iso=float(row["iso"]),
            )
            for row in csv.DictReader(f)
        ]


def _synthetic(intervals, base=datetime(2026, 1, 1)):
    times = np.concatenate([[0.0], np.cumsum(intervals)])
    return [FrameExposure(base + timedelta(seconds=float(t)), 1.0, 8.0, 100.0) for t in times]


def test_seq_ac1_fuji_sunset(fixtures_dir):
    """SEQ-AC1."""
    report = detect_gaps(_load(fixtures_dir, "fuji_sunset"))
    assert report.gaps == []
    assert report.stray == []
    assert report.suggested == (0, 1044)


def test_seq_ac2_skytree_sunrise(fixtures_dir):
    """SEQ-AC2."""
    report = detect_gaps(_load(fixtures_dir, "skytree_sunrise"))
    assert 297 in report.gaps
    assert report.stray == [298, 299, 300, 301]
    assert report.suggested == (0, 297)


def test_seq_ac3_fuji_moonset(fixtures_dir):
    """SEQ-AC3."""
    report = detect_gaps(_load(fixtures_dir, "fuji_moonset"))
    assert report.stray == list(range(0, 97)) + list(range(240, 244))
    assert 239 in report.gaps
    assert 243 in report.gaps
    assert not [i for i in report.gaps if 97 <= i <= 238 or 244 <= i <= 520]
    assert report.suggested == (244, 521)


def test_seq_ac8_gradual_interval_growth():
    """SEQ-AC8."""
    intervals = np.linspace(1, 3, 599)
    jitter = np.random.default_rng(8).normal(0, 0.05, intervals.size)
    for frames in (_synthetic(intervals), _synthetic(intervals + jitter)):
        report = detect_gaps(frames)
        assert report.gaps == []
        assert report.suggested == (0, 599)


def test_seq_ac12_short_single_runs():
    """SEQ-AC12."""
    for n in (15, 2, 19, 20):
        report = detect_gaps(_synthetic(np.ones(n - 1)))
        assert report.gaps == []
        assert report.stray == []
        assert report.suggested == (0, n - 1)


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="time.tzset is POSIX-only")
def test_seq_ac13_dst_change_does_not_shift_intervals(monkeypatch):
    """SEQ-AC13."""
    intervals = np.ones(4499)
    intervals[2999] = 30.0
    frames = _synthetic(intervals, base=datetime(2026, 3, 8, 1, 55))
    assert frames[-1].capture_time == datetime(2026, 3, 8, 3, 10, 28)

    reports = []
    try:
        for tz in ("UTC", "America/New_York"):
            monkeypatch.setenv("TZ", tz)
            time.tzset()
            reports.append(detect_gaps(frames))
        times = [f.capture_time for f in frames]
        naive = [(b - a).total_seconds() for a, b in pairwise(times)]
        local = [b.timestamp() - a.timestamp() for a, b in pairwise(times)]
        assert local != naive
    finally:
        monkeypatch.undo()
        time.tzset()

    for report in reports:
        assert report == GapReport(gaps=[2999], stray=[], suggested=(0, 2999))
    assert reports[0] == reports[1]


def test_seq_ac14_tiny_inputs():
    """SEQ-AC14."""
    assert detect_gaps([FrameExposure(datetime(2026, 1, 1), 1.0, 8.0, 100.0)]) == GapReport(
        gaps=[], stray=[], suggested=(0, 0)
    )
    assert detect_gaps([]) == GapReport(gaps=[], stray=[], suggested=None)


def test_tie_rule():
    """SEQ-R7.5."""
    intervals = np.ones(59)
    intervals[29] = 30.0
    report = detect_gaps(_synthetic(intervals))
    assert report.suggested == (0, 29)
    assert report.stray == []

    intervals = np.ones(34)
    intervals[29] = 30.0
    report = detect_gaps(_synthetic(intervals))
    assert report.stray == [30, 31, 32, 33, 34]
