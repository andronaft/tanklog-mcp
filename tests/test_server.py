"""Control values from the TankLog app's own tests (test/calc_test.dart, test/water_tools_test.dart,
test/wave20_reference_test.dart) and the published tables they cite, through the MCP client the way ChatGPT or Claude
would call the tools.  Run: python -m unittest discover tests"""
import asyncio
import unittest

from tanklog_mcp import core as c


def call(tool, args):
    from mcp import Client

    from tanklog_mcp import server

    async def run():
        async with Client(server.server) as client:
            return await client.call_tool(tool, args)

    r = asyncio.run(run())
    return (not r.is_error, r.structured_content if not r.is_error else r.content[0].text)


class Core(unittest.TestCase):
    def test_eos80_check_values(self):
        # calc_test.dart 'UNESCO 1981 check values'.
        for s, t, rho in ((0, 5, 999.96675), (0, 25, 997.04796), (35, 5, 1027.67547), (35, 25, 1023.34306)):
            self.assertAlmostEqual(c.seawater_density(s, t), rho, delta=1e-5)

    def test_salt_amounts(self):
        # calc_test.dart 'salt for new water and adjustments'.
        self.assertAlmostEqual(c.salt_grams(35, 100), 3581.7, delta=0.1)
        self.assertAlmostEqual(c.salt_to_raise(33, 35, 100), 209.7, delta=0.1)
        self.assertEqual(c.salt_to_raise(35, 33, 100), 0)
        self.assertAlmostEqual(c.fresh_to_lower(35, 33, 350), 20, places=9)

    def test_fertilizer_fractions(self):
        # calc_test.dart 'mass fractions from IUPAC atomic weights'.
        for comp, nut, frac in (("kno3", "no3", 0.6133), ("kno3", "k", 0.3867), ("kh2po4", "po4", 0.6979),
                                ("k2so4", "k", 0.4487), ("mgso4", "mg", 0.0986), ("caso4", "ca", 0.2328)):
            self.assertAlmostEqual(c.fraction(comp, nut), frac, delta=1e-4)

    def test_water_change_rules(self):
        # calc_test.dart 'water change suggestion' and water_tools_test.dart 'changes to a target'.
        self.assertEqual(c.suggestion(35, 5, 30), (20, 29.0))
        self.assertEqual(c.suggestion(40, 0, 32)[0], 20)
        self.assertEqual(c.suggestion(80, 5, 30), (50, 42.5))
        self.assertEqual(c.suggestion(0.5, 0, 0), (50, 0.25))
        self.assertIsNone(c.suggestion(50, 40, 30))
        self.assertEqual(c.changes_to_reach(300, 50, 150, 25 / 140), 5)  # UKAPS case
        self.assertEqual(c.changes_to_reach(2, 8, 6, 0.3), 4)
        self.assertEqual(c.changes_to_reach(100, 0, 25, 0.5), 2)
        self.assertIsNone(c.changes_to_reach(12, 6, 6, 0.3))


class Tools(unittest.TestCase):
    def test_volume(self):
        # calc_test.dart 'tank volume': 30 × 12 × 12 in = 18.70 US gal; water_tools_test 'real volume': 240 L − 15 %.
        ok, r = call("calculate_aquarium_volume", {"length": 30, "width": 12, "water_height": 12, "unit": "in"})
        self.assertTrue(ok, r)
        self.assertAlmostEqual(r["us_gallons"], 18.7, delta=0.05)
        ok, r = call("calculate_aquarium_volume", {"length": 120, "width": 50, "water_height": 40,
                                                   "displacement_percent": 15})
        self.assertEqual((r["litres"], r["water_litres"]), (240, 204))
        ok, r = call("calculate_aquarium_volume", {"shape": "cylinder", "diameter": 30, "water_height": 50})
        self.assertAlmostEqual(r["litres"], 35.34, delta=0.01)

    def test_free_ammonia(self):
        # calc_test.dart (Emerson tables): 1 ppm at pH 8.2, 26 °C → 0.088 ppm NH3;
        # wave20_reference_test.dart (EPA 1984 table): 25 °C pH 7.0 = 0.566 %, 1 ppm at pH 8, 25 °C = 0.054 ppm.
        ok, r = call("calculate_free_ammonia", {"total_ammonia": 1, "ph": 8.2, "temperature": 26})
        self.assertTrue(ok, r)
        self.assertAlmostEqual(r["free_nh3"], 0.088, delta=0.002)
        ok, r = call("calculate_free_ammonia", {"total_ammonia": 1, "ph": 7.0, "temperature": 77,
                                                "temperature_unit": "F"})
        self.assertAlmostEqual(r["free_percent"], 0.566, delta=0.003)
        ok, r = call("calculate_free_ammonia", {"total_ammonia": 1, "ph": 8.0, "temperature": 25})
        self.assertAlmostEqual(r["free_nh3"], 0.054, delta=0.0005)
        self.assertIn("web_calculator", r["more"])

    def test_salinity_convert(self):
        # calc_test.dart '35 ppt reads SG 1.0264 at 25 °C, and back'; the site's table: 1.0269 on 60/60 °F.
        ok, r = call("convert_salinity_and_mix_salt", {"salinity": 35, "salinity_unit": "ppt"})
        self.assertTrue(ok, r)
        self.assertAlmostEqual(r["salinity"]["specific_gravity"], 1.0264, places=4)
        self.assertAlmostEqual(r["salinity"]["specific_gravity_all_scales"]["60/60F"], 1.0269, places=4)
        self.assertAlmostEqual(r["salinity"]["dissolved_salts_g_per_litre"], 35.82, delta=0.01)
        ok, r = call("convert_salinity_and_mix_salt", {"salinity": 1.025})
        self.assertAlmostEqual(r["salinity"]["salinity_ppt"], 33.2, delta=0.1)
        self.assertIn("utm_source=mcp", r["more"]["web_calculator"])
        self.assertIsNone(r["more"]["google_play"])

    def test_salt_mix_and_adjust(self):
        ok, r = call("convert_salinity_and_mix_salt", {"salinity": 35, "salinity_unit": "ppt", "volume": 100})
        self.assertAlmostEqual(r["salt_for_new_water_g"], 3581.7, delta=0.1)
        ok, r = call("convert_salinity_and_mix_salt", {"salinity": 35, "current_salinity": 33,
                                                       "salinity_unit": "ppt", "volume": 100})
        self.assertAlmostEqual(r["salt_to_add_g"], 209.7, delta=0.1)
        ok, r = call("convert_salinity_and_mix_salt", {"salinity": 33, "current_salinity": 35,
                                                       "salinity_unit": "ppt", "volume": 350})
        self.assertAlmostEqual(r["fresh_water_to_replace"], 20, delta=0.01)

    def test_water_change(self):
        # water_tools_test.dart: UKAPS 140 L, 25 L changes, TDS 300 → 150 with new water 50 → 5 changes;
        # KH 8 → 4 with KH 2 water at 30 % → 4 changes, '8 → 6.2 → 4.9 → 4.1 → 3.4'.
        ok, r = call("plan_aquarium_water_change", {"current": 300, "new_water": 50, "target": 150,
                                                    "change_percent": 25 / 140 * 100, "tank_volume": 140})
        self.assertTrue(ok, r)
        self.assertEqual(r["changes_needed"], 5)
        self.assertAlmostEqual(r["water_to_change"], 25, delta=0.01)
        ok, r = call("plan_aquarium_water_change", {"current": 8, "new_water": 2, "target": 4, "change_percent": 30})
        self.assertEqual(r["changes_needed"], 4)
        self.assertEqual([round(v, 1) for v in r["sequence"]], [6.2, 4.9, 4.1, 3.4])
        # calc_test.dart: nitrate 35, tap 5, target 30 → suggest 20 %, 29 after; one change 40 → 20 with tap 5 = 4/7.
        ok, r = call("plan_aquarium_water_change", {"current": 35, "new_water": 5, "target": 30})
        self.assertEqual((r["suggested_percent"], r["after_suggested"]), (20, 29.0))
        ok, r = call("plan_aquarium_water_change", {"current": 40, "new_water": 25, "target": 20})
        self.assertIsNone(r["one_change_percent"])
        self.assertTrue(r["warnings"])

    def test_dosing(self):
        # calc_test.dart: 10 ppm NO3 in 120 L = 1.957 g KNO3; 1 g KH2PO4 in 100 L adds 6.98 ppm PO4;
        # 0.1 ppm Fe from a 7 % label in 200 L = 0.2857 g. water_tools_test.dart: baking soda 3.0 g per °dKH in
        # 100 L (0.65 tsp); Epsom 2 °dGH in 60 L = 5.27 g.
        ok, r = call("dose_aquarium_fertilizer", {"product": "kno3", "volume": 120, "target_rise": 10})
        self.assertTrue(ok, r)
        self.assertAlmostEqual(r["grams"], 1.957, delta=0.001)
        ok, r = call("dose_aquarium_fertilizer", {"product": "kh2po4", "volume": 100, "grams": 1})
        self.assertAlmostEqual(r["rise"]["po4"], 6.98, delta=0.01)
        ok, r = call("dose_aquarium_fertilizer", {"product": "label_percent", "label_percent": 7, "volume": 200,
                                                  "target_rise": 0.1})
        self.assertAlmostEqual(r["grams"], 0.2857, delta=0.0001)
        ok, r = call("dose_aquarium_fertilizer", {"product": "baking_soda", "volume": 100, "target_rise": 1})
        self.assertAlmostEqual(r["grams"], 3.0, delta=0.01)
        self.assertAlmostEqual(r["teaspoons"], 0.65, delta=0.01)
        ok, r = call("dose_aquarium_fertilizer", {"product": "epsom", "volume": 60, "target_rise": 2})
        self.assertAlmostEqual(r["grams"], 5.27, delta=0.01)

    def test_limits(self):
        bad = [
            ("calculate_free_ammonia", {"total_ammonia": float("inf"), "ph": 7, "temperature": 25}),
            ("calculate_free_ammonia", {"total_ammonia": float("nan"), "ph": 7, "temperature": 25}),
            ("calculate_free_ammonia", {"total_ammonia": 1, "ph": 14, "temperature": 25}),
            ("calculate_aquarium_volume", {"length": 1e12, "width": 10, "water_height": 10}),
            ("convert_salinity_and_mix_salt", {"salinity": 35, "salinity_unit": "ppt", "volume": 1e15}),
            ("plan_aquarium_water_change", {"current": 1e9, "target": 10}),
            ("dose_aquarium_fertilizer", {"product": "kno3", "volume": 100}),
            ("dose_aquarium_fertilizer", {"product": "unobtainium", "volume": 100, "grams": 1}),
            ("calculate_aquarium_volume", {}),
        ]
        for tool, args in bad:
            ok, _ = call(tool, args)
            self.assertFalse(ok, (tool, args))
        # The reason reaches the model, not just "Error executing tool".
        ok, msg = call("calculate_free_ammonia", {"total_ammonia": 1, "ph": 7, "temperature": 60})
        self.assertFalse(ok)
        self.assertIn("0–50 °C", msg)
        ok, msg = call("convert_salinity_and_mix_salt", {"salinity": 35})
        self.assertFalse(ok)
        self.assertIn("specific gravity", msg)
        ok, msg = call("plan_aquarium_water_change", {"current": 10})
        self.assertIn("target", msg)


if __name__ == "__main__":
    unittest.main()
