import csv
import io
import unittest

import study


class SourceContract(unittest.TestCase):
    def fixture(self, *, drop=False, duplicate=False, mismatch=False):
        out = io.StringIO(newline='')
        writer = csv.writer(out)
        writer.writerow(('sa', 'naics_sector', 'series', 'geo', 'year', *study.MONTHS))
        rows = []
        for year in (2024, 2025):
            for geo in ('NO', 'MW', 'SO', 'WE', 'US'):
                for code, value in (('BA_BA', 100), ('BA_HBA', 25)):
                    n = value * (4 if geo == 'US' else 1)
                    if mismatch and geo == 'US' and code == 'BA_HBA':
                        n += 1
                    rows.append(('U', 'TOTAL', code, geo, year, *([n] * 12)))
        writer.writerow(('A', 'TOTAL', 'BA_BA', 'US', 2024, *(['bad'] * 12)))
        writer.writerows(reversed(rows[1:] if drop else rows))
        if duplicate:
            writer.writerow(rows[0])
        return io.StringIO(out.getvalue())

    def test_source_extract_is_complete_sorted_and_ignores_unscoped_series(self):
        rows = study.extract(self.fixture())
        self.assertEqual(len(rows), 120)
        self.assertEqual(rows[0], ('2024-01', 'MW', 100, 25))
        self.assertEqual(rows[-1], ('2025-12', 'WE', 100, 25))

    def test_missing_source_series_fails_closed(self):
        with self.assertRaisesRegex(ValueError, 'coverage'):
            study.extract(self.fixture(drop=True))

    def test_duplicate_source_key_fails_closed(self):
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            study.extract(self.fixture(duplicate=True))

    def test_monthly_us_must_equal_its_regions(self):
        with self.assertRaisesRegex(ValueError, 'reconcile'):
            study.extract(self.fixture(mismatch=True))


class AnalysisContract(unittest.TestCase):
    def test_factor_bridge_recovers_within_and_mix_effects(self):
        rows = [('2024-01', 'MW', 100, 10), ('2024-01', 'SO', 100, 50),
                ('2025-01', 'MW', 150, 30), ('2025-01', 'SO', 50, 20)]
        out = study.analyze(rows)['regional_bridge']
        self.assertEqual([r['geo'] for r in out], ['MW', 'SO'])
        self.assertAlmostEqual(sum(r['within_pp'] for r in out), 2.5)
        self.assertAlmostEqual(sum(r['mix_pp'] for r in out), -7.5)

    def test_annual_share_is_ratio_of_sums_and_sensitivity_uses_matched_months(self):
        rows = [('2024-01', 'US', 10, 8), ('2024-12', 'US', 90, 2),
                ('2025-01', 'US', 20, 10), ('2025-12', 'US', 80, 10)]
        out = study.analyze(rows)
        self.assertEqual([r['hba_pct'] for r in out['annual']], [10., 20.])
        self.assertEqual([r['hba_pct'] for r in out['jan_nov']], [80., 50.])

    def test_hash_drift_is_rejected_even_for_valid_shape(self):
        original = SourceContract().fixture()
        payload = study.canonical(study.extract(original))
        with self.assertRaisesRegex(ValueError, 'SHA-256'):
            study.verify_bytes(payload, '0' * 64)

    def test_report_has_reported_values_and_formation_caveat(self):
        rows = study.extract(SourceContract().fixture())
        svg = study.report_svg(study.analyze(rows))
        self.assertIn('25.00%', svg)
        self.assertIn('4,800', svg)
        self.assertIn('not actual employer formations', svg)
        import xml.etree.ElementTree as ET
        self.assertEqual(ET.fromstring(svg).tag, '{http://www.w3.org/2000/svg}svg')
