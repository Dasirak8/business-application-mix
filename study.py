"""Validate and normalize the public monthly Census BFS extract."""

import argparse
import csv
import hashlib
import io
import json
import math
import sqlite3
import tempfile
import time
from collections import defaultdict
from contextlib import closing
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from xml.sax.saxutils import escape

MONTHS = 'jan feb mar apr may jun jul aug sep oct nov dec'.split()
YEARS = (2024, 2025)
REGIONS = ('MW', 'NO', 'SO', 'WE')
GEOS = (*REGIONS, 'US')
SERIES = ('BA_BA', 'BA_HBA')
HEADER = ('sa', 'naics_sector', 'series', 'geo', 'year', *MONTHS)


def extract(stream):
    reader = csv.DictReader(stream)
    if tuple(reader.fieldnames or ()) != HEADER:
        raise ValueError('Census CSV schema mismatch')
    expected = {(str(y), g, s) for y in YEARS for g in GEOS for s in SERIES}
    seen = {}
    for row in reader:
        key = row['year'], row['geo'], row['series']
        if (row['sa'], row['naics_sector']) != ('U', 'TOTAL') or key not in expected:
            continue
        if key in seen:
            raise ValueError(f'duplicate source key: {key}')
        if None in row or any(not (row[m] or '').isascii() or not row[m].isdigit() for m in MONTHS):
            raise ValueError(f'invalid monthly counts for {key}')
        seen[key] = tuple(int(row[m]) for m in MONTHS)
    if seen.keys() != expected:
        raise ValueError(f'incomplete coverage: missing {sorted(expected - seen.keys())}')
    rows = []
    for year in YEARS:
        for i in range(12):
            month = f'{year}-{i + 1:02}'
            for series in SERIES:
                if seen[str(year), 'US', series][i] != sum(seen[str(year), g, series][i] for g in REGIONS):
                    raise ValueError(f'US and regions do not reconcile: {month}, {series}')
            for geo in GEOS:
                total, hba = (seen[str(year), geo, s][i] for s in SERIES)
                if not 0 <= hba <= total or total == 0:
                    raise ValueError(f'invalid HBA subset or denominator: {month}, {geo}')
                rows.append((month, geo, total, hba))
    return sorted(rows)


def validate_snapshot(rows):
    """Require the canonical order, complete grid and both count identities."""
    expected = sorted((f'{y}-{i:02}', g) for y in YEARS for i in range(1, 13) for g in GEOS)
    if [(m, g) for m, g, _, _ in rows] != expected:
        raise ValueError('invalid snapshot key order or coverage')
    by_month = defaultdict(dict)
    for month, geo, total, hba in rows:
        if not 0 <= hba <= total or total == 0:
            raise ValueError('invalid snapshot HBA subset or denominator')
        by_month[month][geo] = (total, hba)
    for month, counts in by_month.items():
        if counts['US'] != tuple(sum(counts[g][i] for g in REGIONS) for i in (0, 1)):
            raise ValueError(f'snapshot counts do not reconcile: {month}')


ROOT = Path(__file__).resolve().parent
SNAPSHOT_HEADER = ('month', 'geo', 'applications', 'high_propensity')
REGION_NAMES = {'MW': 'Midwest', 'NO': 'Northeast', 'SO': 'South', 'WE': 'West'}


def canonical(rows):
    out = io.StringIO(newline='')
    writer = csv.writer(out, lineterminator='\n')
    writer.writerow(SNAPSHOT_HEADER)
    writer.writerows(rows)
    return out.getvalue().encode('ascii')


def verify_bytes(payload, expected):
    actual = hashlib.sha256(payload).hexdigest()
    if actual != expected:
        raise ValueError(f'scoped snapshot SHA-256 differs from lock: {actual}')
    return payload


def analyze(rows):
    with closing(sqlite3.connect(':memory:')) as db:
        db.row_factory = sqlite3.Row
        db.execute('''CREATE TABLE monthly (
            month TEXT, geo TEXT, applications INTEGER NOT NULL,
            high_propensity INTEGER NOT NULL, PRIMARY KEY (month, geo),
            CHECK (high_propensity BETWEEN 0 AND applications AND applications > 0)
        ) WITHOUT ROWID''')
        db.executemany('INSERT INTO monthly VALUES (?, ?, ?, ?)', rows)
        db.executescript((ROOT / 'sql/metrics.sql').read_text(encoding='utf-8'))
        queries = {
            'annual': "SELECT * FROM annual_counts WHERE geo = 'US' ORDER BY year",
            'jan_nov': "SELECT * FROM matched_counts WHERE geo = 'US' ORDER BY year",
            'regional_bridge': 'SELECT * FROM regional_bridge ORDER BY geo',
        }
        return {key: [dict(row) for row in db.execute(query)] for key, query in queries.items()}


def verify_analysis(results):
    old, new = results['annual']
    bridge = results['regional_bridge']
    if {r['geo'] for r in bridge} != set(REGIONS):
        raise ValueError('incomplete bridge')
    for field in ('applications', 'high_propensity'):
        if sum(r[field + '_delta'] for r in bridge) != new[field] - old[field]:
            raise ValueError(f'count bridge does not reconcile: {field}')
    change = new['hba_pct'] - old['hba_pct']
    decomposed = math.fsum(r[key] for r in bridge for key in ('within_pp', 'mix_pp'))
    if not math.isclose(change, decomposed, abs_tol=1e-10):
        raise ValueError('share bridge does not reconcile')


def report_svg(results):
    old, new = results['annual']
    jan_old, jan_new = results['jan_nov']
    regions = results['regional_bridge']
    delta_share = new['hba_pct'] - old['hba_pct']
    within = math.fsum(r['within_pp'] for r in regions)
    mix = math.fsum(r['mix_pp'] for r in regions)
    output = ['<svg xmlns="http://www.w3.org/2000/svg" width="960" height="650" '
              'viewBox="0 0 960 650" role="img" aria-labelledby="title descr">',
              '<title id="title">U.S. business applications, 2024 to 2025</title>',
              '<desc id="descr">Annual KPIs, regional contributions to application volume, '
              'and a decomposition of the change in high-propensity share.</desc>']

    def rect(x, y, w, h, color, radius=0):
        output.append(f'<rect x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" '
                      f'rx="{radius}" fill="{color}"/>')

    def text(x, y, value, size=15, color='#4b5b68', bold=False):
        output.append(f'<text x="{x}" y="{y}" fill="{color}" font-size="{size}" '
                      f'font-weight="{700 if bold else 400}">{escape(value)}</text>')

    navy, teal = '#142738', '#117468'
    rect(0, 0, 960, 650, '#f0f4f5')
    output.append('<g font-family="Arial, sans-serif">')
    text(34, 37, 'ECONOMIC INDICATORS   /   PORTFOLIO CASE STUDY', 13, teal, True)
    text(34, 82, 'U.S. business applications', 37, navy, True)
    text(34, 109, '2024 vs. 2025  |  Census Business Formation Statistics  |  Not seasonally adjusted')
    for i, (label, value, change) in enumerate([
        ('ALL APPLICATIONS', f"{new['applications']:,}",
         f"{new['applications']/old['applications']-1:+.1%} vs. 2024"),
        ('HIGH-PROPENSITY APPLICATIONS', f"{new['high_propensity']:,}",
         f"{new['high_propensity']/old['high_propensity']-1:+.1%} vs. 2024"),
        ('HIGH-PROPENSITY SHARE', f"{new['hba_pct']:.2f}%", f'{delta_share:+.2f} pp vs. 2024'),
    ]):
        x = 34 + 301 * i
        rect(x, 132, 290, 110, '#ffffff', 9)
        text(x + 16, 157, label, 12, teal, True)
        text(x + 16, 193, value, 30, navy, True)
        text(x + 16, 221, change)
    rect(34, 260, 528, 244, '#ffffff', 9)
    text(51, 291, 'Where application volume changed', 20, navy, True)
    text(51, 316, 'Year-over-year change in count; signed from zero')
    rank = sorted(regions, key=lambda r: -r['applications_delta'])
    bound = max((abs(r['applications_delta']) for r in rank), default=0) or 1
    baseline = 275 if any(r['applications_delta'] < 0 for r in rank) else 154
    scale = (112 if baseline == 275 else 235) / bound
    if rank:
        rect(baseline, 331, 1, 145, '#c6d3d9')
    for i, row in enumerate(rank):
        y = 352 + i * 38
        value = row['applications_delta']
        width = value * scale
        text(51, y, REGION_NAMES[row['geo']], 15, navy)
        rect(baseline + min(0, width), y - 12, abs(width), 12, teal if value >= 0 else '#a35222', 2)
        text(410, y, f'{value:+,}', 15, navy, True)
    rect(574, 260, 352, 244, '#ffffff', 9)
    text(591, 291, 'What moved the share?', 20, navy, True)
    text(591, 316, 'Midpoint decomposition (percentage points)')
    for y, label, value in [(358, 'Within-region changes', within),
                            (404, 'Shifts in geographic mix', mix), (463, 'Net share change', delta_share)]:
        text(591, y, label, 15, navy, y == 463)
        text(802, y, f'{value:+.3f} pp', 15, navy, True)
    rect(591, 430, 311, 1, '#d2dce0')
    rect(34, 524, 892, 70, '#dceeea', 9)
    text(51, 549, 'ROBUSTNESS CHECK   /   JANUARY–NOVEMBER ONLY', 12, teal, True)
    text(51, 574, f"High-propensity share: {jan_old['hba_pct']:.2f}% → {jan_new['hba_pct']:.2f}%. "
                  'December excluded in both years.')
    text(34, 625, 'Source: U.S. Census Bureau BFS. High propensity is an application classification, not actual employer formations.', 13)
    output.append('</g></svg>')
    return '\n'.join(output) + '\n'


def atomic_write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(payload)
        except OSError:
            stream.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def download(url):
    limit = 8_000_000
    for attempt in range(3):
        try:
            request = Request(url, headers={
                'User-Agent': 'business-application-mix/1.0', 'Accept': 'text/csv',
            })
            with urlopen(request, timeout=30) as response:
                payload = response.read(limit + 1)
            if len(payload) > limit:
                raise ValueError('Census download exceeds byte budget')
            return payload
        except (URLError, TimeoutError) as exc:
            if attempt == 2 or (isinstance(exc, HTTPError) and exc.code not in (429, 500, 502, 503, 504)):
                raise
            time.sleep(2 ** attempt)
    raise AssertionError('unreachable retry state')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify-source', action='store_true', help='Check the current Census feed against the pinned scope')
    parser.add_argument('--cache', type=Path, default=ROOT / '.cache/bfs_monthly.csv')
    parser.add_argument('--output-dir', type=Path, default=ROOT / 'reports')
    args = parser.parse_args()
    try:
        lock = json.loads((ROOT / 'data/source-lock.json').read_text(encoding='utf-8'))
        snapshot = verify_bytes((ROOT / 'data/monthly.csv').read_bytes(), lock['scoped_sha256'])
        if args.verify_source:
            cached = args.cache.exists()
            raw = args.cache.read_bytes() if cached else download(lock['source_url'])
            with io.StringIO(raw.decode('utf-8-sig'), newline='') as stream:
                verify_bytes(canonical(extract(stream)), lock['scoped_sha256'])
            if not cached:
                atomic_write(args.cache, raw)
        loaded = csv.reader(io.StringIO(snapshot.decode('ascii'), newline=''))
        if tuple(next(loaded)) != SNAPSHOT_HEADER:
            raise ValueError('snapshot schema mismatch')
        rows = [(m, g, int(a), int(h)) for m, g, a, h in loaded]
        validate_snapshot(rows)
        results = analyze(rows)
        verify_analysis(results)
        serializable = {
            name: [{key: round(value, 9) if isinstance(value, float) else value
                    for key, value in row.items()} for row in entries]
            for name, entries in results.items()
        }
        stable = json.dumps(serializable, indent=2, allow_nan=False)
        atomic_write(args.output_dir / 'metrics.json', (stable + '\n').encode('utf-8'))
        atomic_write(args.output_dir / 'brief.svg', report_svg(results).encode('utf-8'))
        print(f'Verified {len(rows)} month/geography rows; wrote metrics.json and brief.svg.')
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.exit(1, f'Error: {exc}\n')


if __name__ == '__main__':
    main()
