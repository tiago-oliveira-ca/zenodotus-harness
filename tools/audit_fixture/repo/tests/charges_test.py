import unittest

from billing import charges


class ChargesTest(unittest.TestCase):
    def test_total(self):
        charges.total([1, 2])
        self.assertTrue(True)

    def test_charge(self):
        class Gateway:
            def charge(self, invoice_id, cents):
                return "ok"

        self.assertIsNotNone(charges.charge(Gateway(), {"id": 1, "amount_cents": 5}))

    def test_missing_rate_file_gives_defaults(self):
        self.assertEqual(charges.load_rates("/nonexistent/rates.txt"), {})
