"""本地量价换算的守恒、单位歧义和运行时间边界。"""
import unittest

from . import compatible, convert_input, daily_product_kg, operating_days, scale, validate_units


def line(unit, quantity=1, price_unit="kg", price=10, basis="operating_day", **fields):
    return dict(
        quantity_unit=unit,
        quantity=quantity,
        price=price,
        price_unit=price_unit,
        basis=basis,
        **fields,
    )


class TestUnits(unittest.TestCase):
    def test_compound_units_and_cost(self):
        for product, amount in [("acid_kg", 36000), ("acid_t", 36)]:
            plant = {"plant_products": {product: {"production": amount}}}
            daily = daily_product_kg(plant)
            self.assertEqual(daily, 36000)
            for unit, value, basis in [
                ("kg/t", 834, "t_product"),
                ("g/kg", 834, "kg_product"),
                ("kg", 834, "t_product"),
                ("kg/year", 30024 * 300, "year"),
            ]:
                row = line(unit, value, "t", 38.4, basis)
                out = convert_input(row, "kg", daily, 300, factor=1.1)
                self.assertAlmostEqual(out.consumption, 30024)
                self.assertAlmostEqual(out.price, 0.0384 * 1.1)
                self.assertAlmostEqual(out.daily_cost, 30.024 * 38.4 * 1.1)
            power = convert_input(line("MWh/t", 4, "kWh", 0.05, "t_product"), "kWh", daily, 300)
            self.assertEqual(power.source_daily, 144)
            self.assertEqual(power.consumption, 144000)
            self.assertEqual(power.daily_cost, 7200)

    def test_rates_and_utilization(self):
        for hours, utilization in [(4, 1), (24, 1 / 6)]:
            days = operating_days(utilization)
            row = line("MW", 100, "MWh", 50, "rate", hours_per_operating_day=hours)
            out = convert_input(row, "kWh", None, days)
            self.assertAlmostEqual(out.consumption * days, 146000000)
            self.assertAlmostEqual(out.daily_cost * days, 7300000)
        for unit, value in [("kg/s", 0.5), ("t/h", 1.8)]:
            out = convert_input(
                line(unit, value, basis="rate", hours_per_operating_day=10), "kg", None, 300
            )
            self.assertAlmostEqual(out.consumption, 18000)
            self.assertAlmostEqual(out.daily_cost, 180000)

    def test_dimensions_and_aliases(self):
        self.assertAlmostEqual(scale("GJ", "kWh"), 1000 / 3.6)
        self.assertAlmostEqual(scale("kWh", "MJ"), 3.6)
        self.assertAlmostEqual(scale("short ton", "kg"), 907.18474)
        self.assertEqual(scale("公吨", "kg"), 1000)
        self.assertAlmostEqual(scale("L", "m³"), 0.001)
        self.assertEqual(scale("Nm³", "Nm3"), 1)
        for source, target in [
            ("Nm3", "m3"),
            ("m3", "kg"),
            ("ton", "kg"),
            ("unknown", "unknown"),
            ("MW", "MWh"),
        ]:
            self.assertFalse(compatible(source, target))
            with self.assertRaises(ValueError):
                scale(source, target)

    def test_thermal_energy(self):
        row = line("MWth", 2, "GJ", 10, "rate", hours_per_operating_day=12)
        self.assertEqual(validate_units(row), "kWhth")
        out = convert_input(row, "kWhth", None, 300)
        self.assertAlmostEqual(out.daily_cost, 864)
        self.assertEqual(validate_units(line("GJ", price_unit="MWhth")), "kWhth")
        with self.assertRaises(ValueError):
            convert_input(row, "kWh", None, 300)
        with self.assertRaises(ValueError):
            validate_units(dict(row, price_unit="MWh_e"))

    def test_invalid_bases(self):
        for row in [
            line("kg/t", basis="kg_product"),
            line("kg/s"),
            line("kg", basis="rate"),
            line("MW", price_unit="MWh", basis="rate"),
            line("kg/h", basis="rate", hours_per_operating_day=25),
            line("kg/s", basis="rate", hours_per_operating_day=0),
            line("kg", hours_per_operating_day=12),
            line("kg", float("nan")),
            line("kg", price=float("inf")),
            line("kg", price_unit="m3"),
        ]:
            with self.subTest(row=row), self.assertRaises(ValueError):
                convert_input(row, "kg", 36000, 300)
        for utilization in [0, 1.1, float("nan")]:
            with self.assertRaises(ValueError):
                operating_days(utilization)
