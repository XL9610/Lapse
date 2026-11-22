"""SEQ-R7 gap and stray-frame detection against the fixture CSVs and synthetic sequences."""

import csv
from datetime import datetime

import numpy as np
import pytest

from lapse.core.sequence import FrameExposure, GapReport, detect_gaps


def _load(fixtures_dir, name):
    with open(fixtures_dir / "footage" / name / "frames.csv", encoding="utf-8") as f:
        return [
            FrameExposure(
                capture_time=datetime.fromisoformat(row["capture_time"]).timestamp(),
                shutter_s=float(row["shutter_s"]),
                aperture=float(row["aperture"]),
                iso=float(row["iso"]),
            )
            for row in csv.DictReader(f)
        ]


def _synthetic(intervals):
    times = np.concatenate([[0.0], np.cumsum(intervals)])
    return [FrameExposure(float(t), 1.0, 8.0, 100.0) for t in times]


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


def test_edge_cases():
    assert detect_gaps([FrameExposure(0.0, 1.0, 8.0, 100.0)]) == GapReport(
        gaps=[], stray=[], suggested=(0, 0)
    )
    with pytest.raises(ValueError):
        detect_gaps([])
