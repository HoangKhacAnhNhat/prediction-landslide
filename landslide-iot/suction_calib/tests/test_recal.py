import datetime as dt

import numpy as np
import pytest

from suction_calib import recal

UTC = dt.timezone.utc


def _series(days=130, step_h=6, drift=-0.05):
    t0 = dt.datetime(2027, 1, 1, tzinfo=UTC)
    times = [t0 + dt.timedelta(hours=h) for h in range(0, days * 24, step_h)]
    d = np.array([(t - t0).total_seconds() / 86400 for t in times])
    base = -20 + 5 * np.sin(d)
    true = base - 2 + drift * d
    inwin = (d < 7) | ((d >= 60) & (d < 63)) | ((d >= 120) & (d < 123))
    y = np.where(inwin, true, np.nan)
    return t0, times, d, base, true, y


def test_windows_r7_3_60():
    t0 = dt.datetime(2027, 1, 1, tzinfo=UTC)
    w = recal.windows(t0, t0 + dt.timedelta(days=130))
    assert [(a - t0).days for a, _, _ in w] == [0, 60, 120]
    assert [(b - a).days for a, b, _ in w] == [7, 3, 3]


def test_offsets_follow_window_means_and_apply_after_window_end():
    t0, times, d, base, true, y = _series()
    offs = recal.offsets(times, base, y, t0)
    m0 = d < 7
    assert offs[0]["offset_kpa"] == pytest.approx(np.mean(true[m0] - base[m0]))
    m1 = (d >= 60) & (d < 63)
    assert offs[1]["offset_kpa"] == pytest.approx(np.mean(true[m1] - base[m1]))
    corr = recal.apply(times, base, offs)
    assert np.isnan(corr[d < 7]).all()  # chưa hết cửa sổ đầu: chưa có offset
    j = np.where((d >= 7) & (d < 63))[0]
    assert corr[j] == pytest.approx(np.minimum(base[j] + offs[0]["offset_kpa"], 0))
    j = np.where(d >= 63)[0][:5]
    assert corr[j] == pytest.approx(np.minimum(base[j] + offs[1]["offset_kpa"], 0))


def test_cavitated_tensiometer_dropped_and_empty_window_keeps_offset():
    t0, times, d, base, true, y = _series()
    y = y.copy()
    y[(d >= 60) & (d < 63)] = -95.0  # xâm thực: bỏ
    offs = recal.offsets(times, base, y, t0)
    assert offs[1]["dung"] is False and offs[1]["offset_kpa"] == offs[0]["offset_kpa"]


def test_overdue_flag():
    rec = {"protocol": {"k": 7, "r": 3, "T": 60},
           "latest": {"ket_thuc": "2027-01-08T00:00:00+00:00", "offset_kpa": -2.0}}
    assert recal.current_offset(rec, dt.datetime(2027, 2, 1, tzinfo=UTC)) == (-2.0, [])
    assert recal.current_offset(rec, dt.datetime(2027, 4, 1, tzinfo=UTC))[1] == ["HIEU_CHINH_TENSIOMETER_QUA_HAN"]


def test_time_without_timezone_rejected():
    with pytest.raises(ValueError):
        recal.parse_time("2027-01-01T00:00:00")
