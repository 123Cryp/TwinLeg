"""A leg that cannot be paid would put an honest payer in breach."""
import json
import unittest

from _bootstrap import *


class BitcoinAddresses(unittest.TestCase):
    def test_published_vectors(self):
        for addr, network in (
            ("BC1QW508D6QEJXTDG4Y5R3ZARVARY0C5XW7KV8F3T4", "main"),
            ("tb1qw508d6qejxtdg4y5r3zarvary0c5xw7kxpjzsx", "test"),
            ("tb1qrp33g0q5c5txsp9arysrx4k6zdkfs4nce4xj0gdcccefvpysxf3q0sl5k7", "test"),
            ("bc1p0xlxvlhemja6c4dqv22uapctqupfhlxm9h8z3k2e72q4k9hcz7vqzk5jj0", "main"),
            ("1BvBMSEYstWetqTFn5Au4m4GFg7xJaNVN2", "main"),
            ("3J98t1WpEZ73CNmQviecrnyiWrnqRhWNLy", "main"),
            ("mipcBbFg9gMiCh81Kj8tqqdgoZub1ZJRfn", "test"),
        ):
            self.assertEqual(m._btc_network(addr), network, addr)

    def test_bad_addresses(self):
        for addr in (
            "tb1qw508d6qejxtdg4y5r3zarvary0c5xw7kxpjzsq",
            "tb1Qw508d6qejxtdg4y5r3zarvary0c5xw7kxpjzsx",
            "bc1qw508d6qejxtdg4y5r3zarvary0c5xw7kemeawh",
            "tb1" + "b" * 39, "tb1qqqq", "bc1", "",
            "1BvBMSEYstWetqTFn5Au4m4GFg7xJaNVN3", "1" * 30, "z" * 34, "3J98t1WpEZ73CNmQviecrnyiWrnqRhWNL0",
        ):
            self.assertEqual(m._btc_network(addr), "", addr)

    def test_a_single_wrong_character_is_always_caught(self):
        good = btc_addr(7)
        for i in range(4, len(good)):
            for ch in "qpz":
                if good[i] != ch:
                    self.assertEqual(m._btc_network(good[:i] + ch + good[i + 1:]), "")

    def test_trade_with_an_unpayable_recipient_is_refunded(self):
        for bad in (leg_b(recipient=btc_addr(2)[:-1] + "q" if btc_addr(2)[-1] != "q" else btc_addr(2)[:-1] + "p"),
                    leg_b(recipient=btc_addr(2, "bc")),
                    leg_b(payer=btc_addr(2, "bc"))):
            c = make_contract()
            set_now(0)
            set_caller(PARTY_A)
            r = result_of(call_payable(c, "create_trade", 1000, PARTY_B, "t", json.dumps(leg_a()), json.dumps(bad), 0, 0, 1))
            self.assertEqual((r["ok"], r["refunded"]), (False, "1000"))

    def test_the_zero_address_is_refused(self):
        with self.assertRaises(ValueError):
            m._validate_leg(json.dumps(leg_a(recipient="0x" + "0" * 40)), BASE, "leg_a")


class ClaimsAfterAnOverturn(unittest.TestCase):
    def test_a_ruling_never_drops_a_payment_tier_one_used(self):
        """Every admissible outcome keeps each proven leg on the same
        transaction, so an overturn can only add a claim."""
        for a in ("on_time", "late", "none"):
            for b in ("on_time", "late", "none"):
                def ev(status, name):
                    near = [] if status != "none" else ["on_time", "late"]
                    return {"status": status, "tx": "" if status == "none" else name, "lenient": near,
                            "lenient_tx": {k: name + k for k in near}}
                ea, eb = ev(a, "A"), ev(b, "B")
                for outcome in m._admissible(ea, eb):
                    pair = m._pair_for(outcome, ea, eb)
                    if a != "none":
                        self.assertEqual(pair[0], a)
                    if b != "none":
                        self.assertEqual(pair[1], b)


if __name__ == "__main__":
    unittest.main()
