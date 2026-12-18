"""Cost testleri (ağsız): x-cost/metrics.cost çıkarma, µUSD, katmanlı fiyat."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from adv_llm.core.cost import (
    catalog_cost_usd,
    extract_response_cost,
    microusd_to_usd,
    resolve_cost_usd,
    usd_to_microusd,
)


class ExtractResponseCostTest(unittest.TestCase):
    def test_plain_number(self):
        self.assertEqual(extract_response_cost(headers={"x-cost": "0.00015"}), 0.00015)

    def test_dollar_sign(self):
        self.assertEqual(extract_response_cost(headers={"x-cost": "$0.00015"}), 0.00015)

    def test_usd_suffix(self):
        self.assertEqual(extract_response_cost(headers={"x-cost": "0.00015 USD"}), 0.00015)

    def test_header_case_insensitive(self):
        self.assertEqual(extract_response_cost(headers={"X-Cost": "0.00015"}), 0.00015)

    def test_other_cost_header(self):
        self.assertEqual(
            extract_response_cost(headers={"x-something-cost": "0.0075"}), 0.0075
        )

    def test_body_metrics_cost(self):
        body = {"metrics": {"cost": 0.00751875}, "status": "COMPLETED"}
        self.assertEqual(extract_response_cost(body=body), 0.00751875)

    def test_remaining_credits_not_matched(self):
        # remaining_credits adında 'cost' yok → eşleşmemeli
        body = {"remaining_credits": 100.0}
        self.assertIsNone(extract_response_cost(body=body))

    def test_cost_wins_over_remaining_credits(self):
        body = {"remaining_credits": 100.0, "metrics": {"cost": 0.00015}}
        self.assertEqual(extract_response_cost(body=body), 0.00015)

    def test_scientific_notation(self):
        # segmind x-cost bilimsel gösterimle gelir; üssüz regex 100.000x şişirirdi
        self.assertEqual(extract_response_cost(headers={"x-cost": "5.609e-05"}), 5.609e-05)
        self.assertEqual(extract_response_cost(headers={"x-cost": "1.5E-4"}), 1.5e-04)

    def test_none_when_no_cost_anywhere(self):
        self.assertIsNone(extract_response_cost(headers={"content-type": "application/json"}))

    def test_header_priority_over_body(self):
        self.assertEqual(
            extract_response_cost(
                headers={"x-cost": "0.00015"}, body={"metrics": {"cost": 0.999}}
            ),
            0.00015,
        )


class MicroUsdTest(unittest.TestCase):
    def test_sub_cent_conversion(self):
        self.assertEqual(usd_to_microusd(0.00015), 150)

    def test_roundtrip(self):
        self.assertAlmostEqual(microusd_to_usd(150), 0.00015, places=6)

    def test_integer_dollar(self):
        self.assertEqual(usd_to_microusd(1.0), 1_000_000)


class CatalogCostTest(unittest.TestCase):
    def test_flat_pricing(self):
        pricing = {"in_per_m": 2.0, "out_per_m": 10.0}
        # 1M in + 1M out = 2 + 10 = 12
        self.assertAlmostEqual(catalog_cost_usd(pricing, 1_000_000, 1_000_000), 12.0)

    def test_tiered_pricing(self):
        pricing = {
            "in_per_m": 1.0,
            "out_per_m": 2.0,
            "tier_tokens": 1000,
            "in_per_m_gt": 2.0,
            "out_per_m_gt": 4.0,
        }
        # in: 1000 base + 500 gt = (1000/1e6)*1 + (500/1e6)*2 = 0.001 + 0.001
        # out: 1000 base + 500 gt = (1000/1e6)*2 + (500/1e6)*4 = 0.002 + 0.002
        # total = 0.006
        self.assertAlmostEqual(catalog_cost_usd(pricing, 1500, 1500), 0.006)

    def test_no_pricing_zero(self):
        self.assertEqual(catalog_cost_usd(None, 1000, 1000), 0.0)

    def test_tier_defaults_to_base_when_gt_missing(self):
        pricing = {"in_per_m": 1.0, "out_per_m": 2.0, "tier_tokens": 1000}
        # gt alanları yok → base oran devam
        self.assertAlmostEqual(catalog_cost_usd(pricing, 2000, 0), 0.002)


class ResolveCostTest(unittest.TestCase):
    def test_response_cost_wins(self):
        self.assertEqual(resolve_cost_usd(0.00015, {"in_per_m": 99.0}, 1, 1), 0.00015)

    def test_falls_back_to_catalog(self):
        pricing = {"in_per_m": 2.0, "out_per_m": 10.0}
        self.assertAlmostEqual(resolve_cost_usd(None, pricing, 1_000_000, 1_000_000), 12.0)

    def test_zero_when_nothing(self):
        self.assertEqual(resolve_cost_usd(None, None, 1000, 1000), 0.0)


if __name__ == "__main__":
    unittest.main()
