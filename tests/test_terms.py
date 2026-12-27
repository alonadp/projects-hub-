import unittest

from app import terms, siteinfo


class TermsTests(unittest.TestCase):
    def test_free_start_deposit_and_hourly_return(self):
        report = terms.inspect({"needs_investment": False}, {
            "withdrawals": [
                "Минимальный депозит по заявлению проекта: 0,1 SOL или 10 USDT (не проверено)",
                "Начисления после циклов кормления по 6 часов, заявлено 0,5% за цикл",
            ],
            "sources": [{"title": "Официальный аккаунт: 0,5% за 6-часовой цикл"}],
        })
        self.assertEqual(report["investment"], "mixed")
        self.assertIn("депозит", report["investment_label"])
        self.assertAlmostEqual(report["high_return"]["daily_percent"], 2)

    def test_clear_high_rate_and_not_fee(self):
        self.assertEqual(terms.inspect({"claimed_income": "1% в день"})["high_return"]["daily_percent"], 1)
        self.assertEqual(terms.inspect({"claimed_income": "0.5% per 6 hours"})["high_return"]["daily_percent"], 2)
        for text in ("Комиссия вывода 2% в день", "Скидка 10% ежедневно", "Реферальная комиссия 5% в день",
                     "50% в год", "0,1% в день", "0,5% за цикл"):
            with self.subTest(text=text):
                self.assertIsNone(terms.inspect({"claimed_income": text})["high_return"])

    def test_deposit_without_free_claim_and_without_required_claim(self):
        self.assertEqual(terms.inspect({}, {"withdrawals": ["депозит 10 USDT"]})["investment"], "deposit")
        self.assertEqual(terms.inspect({"needs_investment": True})["investment"], "required")
        self.assertEqual(terms.inspect({"needs_investment": False}, {"withdrawals": ["минимальный депозит не найден"]})["investment"], "free")
        self.assertEqual(terms.inspect({"needs_investment": False}, {"withdrawals": ["депозит 0 USDT"]})["investment"], "free")
        self.assertEqual(terms.inspect()["investment"], "unknown")

    def test_clean_extract_details(self):
        report = terms.inspect(siteinfo.clean({"needs_investment": False, "investment_details": "Бесплатный старт; депозит 10 USDT"}))
        self.assertEqual(report["investment"], "mixed")


if __name__ == "__main__":
    unittest.main()
