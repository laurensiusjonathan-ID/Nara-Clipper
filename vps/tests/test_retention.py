# vps/tests/test_retention.py
"""Retention cleaner: cutoff logic, language-bucket discovery, dry-run safety."""
import sys, os, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import retention

NOW = 1_700_000_000.0
DAY = 86400


def _make_old(path):
    os.makedirs(path, exist_ok=True)
    with open(os.path.join(path, 'a.bin'), 'wb') as f:
        f.write(b'x' * 1000)
    os.utime(path, (NOW - 10 * DAY, NOW - 10 * DAY))


def _make_fresh(path):
    os.makedirs(path, exist_ok=True)
    with open(os.path.join(path, 'a.bin'), 'wb') as f:
        f.write(b'y' * 2000)
    os.utime(path, (NOW - 1 * DAY, NOW - 1 * DAY))


def test_temp_job_dirs_flat_discovery(tmp_path):
    temp = tmp_path / 'temp'
    _make_old(str(temp / 'job-old'))
    _make_fresh(str(temp / 'job-new'))
    (temp / 'stray.txt').write_text('keep me')

    details, freed = retention.clean(str(temp), days=7, apply=False, now=NOW)
    assert [os.path.basename(p) for p, _ in details] == ['job-old']
    assert freed == 1000
    # dry-run: nothing deleted
    assert (temp / 'job-old').exists() and (temp / 'stray.txt').exists()


def test_output_language_bucket_descended(tmp_path):
    out = tmp_path / 'output'
    _make_old(str(out / 'id' / 'job-old'))
    _make_fresh(str(out / 'id' / 'job-new'))
    _make_old(str(out / 'en' / 'job-old2'))

    # dirs are 10 days old (NOW-10d); a 5-day cutoff expires them
    details, freed = retention.clean(str(out), days=5, apply=True, now=NOW)
    names = sorted(os.path.basename(p) for p, _ in details)
    assert names == ['job-old', 'job-old2']
    assert freed == 2000
    assert not (out / 'id' / 'job-old').exists()
    assert (out / 'id' / 'job-new').exists()
    assert (out / 'en').exists()  # bucket survives, only expired jobs removed


def test_apply_deletes_temp_but_keeps_fresh(tmp_path):
    temp = tmp_path / 'temp'
    _make_old(str(temp / 'job-old'))
    _make_fresh(str(temp / 'job-new'))
    retention.clean(str(temp), days=7, apply=True, now=NOW)
    assert not (temp / 'job-old').exists()
    assert (temp / 'job-new').exists()


def test_missing_base_is_noop(tmp_path):
    details, freed = retention.clean(str(tmp_path / 'nope'), days=7, now=NOW)
    assert details == [] and freed == 0
