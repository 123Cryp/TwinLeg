import json
import unittest

from _bootstrap import *


def validate(**over):
    return m._validate_leg(json.dumps(leg_a(**over)), None, "leg_a")


def validate_b(**over):
    return m._validate_leg(json.dumps(leg_b(**over)), None, "leg_b")


class LegValidation(unittest.TestCase):
    def test_valid_evm_leg_is_normalised(self):
        leg = m._validate_leg(json.dumps(leg_a(recipient=A_RECIPIENT.upper().replace("0X", "0x"))), None, "leg_a")
        self.assertEqual(leg["recipient"], A_RECIPIENT)
        self.assertEqual(leg["amount"], "1000")
        self.assertEqual(leg["explorers"], [EVM_HOST])

    def test_valid_btc_leg(self):
        leg = validate_b()
        self.assertEqual(leg["kind"], "btc")
        self.assertEqual(leg["explorers"], [BTC_EXPLORER])

    def test_not_json_object(self):
        for raw in ("", "[]", "7", "null", "{"):
            with self.assertRaises(ValueError):
                m._validate_leg(raw, None, "leg_a")

    def test_unknown_field_rejected(self):
        with self.assertRaises(ValueError):
            validate(extra="x")

    def test_bad_kind(self):
        with self.assertRaises(ValueError):
            validate(kind="solana")

    def test_bad_chain_label(self):
        for chain in ("", "A", "x", "has space", "-lead", "x" * 40):
            with self.assertRaises(ValueError, msg=chain):
                validate(chain=chain)

    def test_bad_recipient(self):
        for rec in ("", "0x12", "0x" + "zz" * 20, "nothex"):
            with self.assertRaises(ValueError, msg=rec):
                validate(recipient=rec)

    def test_btc_recipient_formats(self):
        validate_b(recipient="1BoatSLRHtKNngkdXEeobR76b53LETtpyT", payer="", explorers=["mempool.space"])
        validate_b(recipient="bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq", payer="", explorers=["mempool.space"])
        with self.assertRaises(ValueError):
            validate_b(recipient="0x" + "11" * 20)

    def test_payer_optional_but_validated(self):
        self.assertEqual(validate(payer="")["payer"], "")
        with self.assertRaises(ValueError):
            validate(payer="0x12")

    def test_token_rules(self):
        self.assertEqual(validate(token=USDT.upper().replace("0X", "0x"), decimals=6, symbol="USDT")["token"], USDT)
        with self.assertRaises(ValueError):
            validate(token="0x12", decimals=6)
        with self.assertRaises(ValueError):
            validate_b(token=USDT)

    def test_amount_is_raw_integer(self):
        for amount in ("0", "-1", "1.5", "abc", "", "1e3", "9" * 80):
            with self.assertRaises(ValueError, msg=amount):
                validate(amount=amount)

    def test_amount_leading_zeros_are_normalised(self):
        self.assertEqual(validate(amount="0001000")["amount"], "1000")

    def test_decimals_rules(self):
        with self.assertRaises(ValueError):
            validate(decimals=6)
        with self.assertRaises(ValueError):
            validate_b(decimals=18)
        with self.assertRaises(ValueError):
            validate(token=USDT, decimals=37)
        with self.assertRaises(ValueError):
            validate(token=USDT, decimals="x")

    def test_symbol_rules(self):
        for sym in ("", "a b", "x" * 13, "E-TH"):
            with self.assertRaises(ValueError, msg=sym):
                validate(symbol=sym)

    def test_deadline_must_be_iso(self):
        with self.assertRaises(ValueError):
            validate(deadline="tomorrow")

    def test_explorers_required_and_limited(self):
        for ex in ([], "x", None, ["a.example.com", "b.example.org", "c.example.net", "d.example.io"]):
            with self.assertRaises(ValueError, msg=str(ex)):
                validate(explorers=ex)

    def test_explorer_host_syntax(self):
        for ex in ("nodot", "has space.com", "bad..host.com", "https://x.com", "x.com:8080", "-x.com"):
            with self.assertRaises(ValueError, msg=ex):
                validate(explorers=[ex])

    def test_duplicate_explorer_rejected(self):
        with self.assertRaises(ValueError):
            validate(explorers=["a.example.com", "a.example.com"])

    def test_same_registrable_domain_rejected_within_a_leg(self):
        with self.assertRaises(ValueError):
            validate(explorers=["eth.blockscout.com", "base.blockscout.com"])
        validate(explorers=["eth.blockscout.com", "etherscan.io"])

    def test_registrable_domain_with_second_level_suffix(self):
        self.assertEqual(m._registrable("a.b.example.co.uk"), "example.co.uk")
        self.assertEqual(m._registrable("eth.blockscout.com"), "blockscout.com")
        self.assertEqual(m._registrable("example.com"), "example.com")

    def test_evm_explorer_cannot_carry_a_prefix(self):
        with self.assertRaises(ValueError):
            validate(explorers=["x.example.com/signet"])

    def test_btc_prefix_must_be_a_known_network(self):
        validate_b(recipient=btc_addr(2, "bc"), payer="", explorers=["mempool.space"])
        validate_b(explorers=["mempool.space/testnet4"])
        with self.assertRaises(ValueError):
            validate_b(explorers=["mempool.space/evil"])

    def test_explorers_are_sorted_and_lowercased(self):
        leg = validate(explorers=["ZZ.example.com", "aa.example.org"])
        self.assertEqual(leg["explorers"], ["aa.example.org", "zz.example.com"])


class CreateTrade(unittest.TestCase):
    def setUp(self):
        self.c = make_contract()
        set_now(0)
        set_caller(PARTY_A)

    def create(self, value=1000, party_b=PARTY_B, terms="t", a=None, b=None, grace=0, bps=0, hosts=1):
        return result_of(call_payable(self.c, "create_trade", value, party_b, terms,
                                      json.dumps(a or leg_a()), json.dumps(b or leg_b()), grace, bps, hosts))

    def test_create_ok_records_both_anchors(self):
        r = self.create()
        self.assertTrue(r["ok"])
        t = trade(self.c, r["trade_id"])
        self.assertEqual(t["status"], "created")
        self.assertEqual(t["legs"]["a"]["recipient"], A_RECIPIENT)
        self.assertEqual(t["legs"]["b"]["amount"], "50000")
        self.assertEqual(t["stake_amount"], "1000")
        self.assertEqual(self.c.total_trades(), 1)

    def test_bad_input_is_refunded_not_reverted(self):
        before = int(self.c.get_pending_withdrawal(PARTY_A))
        r = self.create(terms="")
        self.assertFalse(r["ok"])
        self.assertEqual(r["refunded"], "1000")
        self.assertEqual(int(self.c.get_pending_withdrawal(PARTY_A)) - before, 1000)
        self.assertEqual(self.c.total_trades(), 0)

    def test_stake_below_minimum_refunded(self):
        r = self.create(value=0)
        self.assertFalse(r["ok"])
        self.assertEqual(r["refunded"], "0")

    def test_party_b_must_differ_and_be_an_address(self):
        self.assertFalse(self.create(party_b=PARTY_A)["ok"])
        self.assertFalse(self.create(party_b="0x12")["ok"])

    def test_same_chain_rejected(self):
        self.assertFalse(self.create(b=leg_b(chain="base-sepolia"))["ok"])

    def test_shared_explorer_rejected(self):
        self.assertFalse(self.create(b=leg_b(kind="evm", chain="other-chain", recipient=A_RECIPIENT, payer="",
                                              decimals=18, explorers=[EVM_HOST]))["ok"])

    def test_two_blockscout_chains_are_allowed(self):
        r = self.create(b=leg_b(kind="evm", chain="eth-sepolia", recipient=A_PAYER, payer="",
                                decimals=18, symbol="ETH", explorers=["eth-sepolia.blockscout.com"]))
        self.assertTrue(r["ok"], r)

    def test_deadline_bounds_per_leg(self):
        self.assertFalse(self.create(a=leg_a(deadline=iso(10)))["ok"])
        self.assertFalse(self.create(b=leg_b(deadline=iso(40 * DAY)))["ok"])

    def test_each_leg_has_its_own_deadline(self):
        t = trade(self.c, self.create()["trade_id"])
        self.assertNotEqual(t["legs"]["a"]["deadline"], t["legs"]["b"]["deadline"])

    def test_grace_penalty_hosts_bounds(self):
        self.assertFalse(self.create(grace=-1)["ok"])
        self.assertFalse(self.create(grace=8 * DAY)["ok"])
        self.assertFalse(self.create(bps=5001)["ok"])
        self.assertFalse(self.create(hosts=0)["ok"])
        self.assertFalse(self.create(hosts=3)["ok"])
        self.assertFalse(self.create(hosts=2)["ok"])
        two = leg_a(explorers=[EVM_HOST, "explorer.example.org"]), leg_b(explorers=[BTC_EXPLORER, "btc.example.net/signet"])
        self.assertTrue(self.create(a=two[0], b=two[1], grace=7 * DAY, bps=5000, hosts=2)["ok"])

    def test_terms_length_limit(self):
        self.assertFalse(self.create(terms="x" * 2001)["ok"])

    def test_trade_ids_increment(self):
        self.assertEqual(self.create()["trade_id"], "trade_0")
        a, b = fresh_legs(1)
        self.assertEqual(self.create(a=a, b=b)["trade_id"], "trade_1")


class AcceptAndCancel(unittest.TestCase):
    def setUp(self):
        self.c = make_contract()
        self.tid = new_trade(self.c)

    def accept(self, caller, value=1000):
        set_caller(caller)
        return result_of(call_payable(self.c, "accept_trade", value, self.tid))

    def test_accept_opens_the_trade(self):
        self.assertTrue(self.accept(PARTY_B)["ok"])
        t = trade(self.c, self.tid)
        self.assertEqual(t["status"], "open")
        self.assertIn("evidence_deadline", t)

    def test_wrong_caller_refunded(self):
        r = self.accept(STRANGER)
        self.assertFalse(r["ok"])
        self.assertEqual(int(self.c.get_pending_withdrawal(STRANGER)), 1000)
        self.assertEqual(trade(self.c, self.tid)["status"], "created")

    def test_wrong_amount_refunded(self):
        r = self.accept(PARTY_B, value=999)
        self.assertFalse(r["ok"])
        self.assertEqual(int(self.c.get_pending_withdrawal(PARTY_B)), 999)

    def test_accept_after_first_deadline_refunded(self):
        set_now(2 * HOUR + 1)
        self.assertFalse(self.accept(PARTY_B)["ok"])

    def test_accept_twice_refunded(self):
        self.accept(PARTY_B)
        self.assertFalse(self.accept(PARTY_B)["ok"])

    def test_unknown_trade_refunded(self):
        set_caller(PARTY_B)
        r = result_of(call_payable(self.c, "accept_trade", 1000, "trade_99"))
        self.assertFalse(r["ok"])

    def test_cancel_only_by_party_a_before_acceptance(self):
        set_caller(PARTY_B)
        with self.assertRaises(gl.vm.UserError):
            self.c.cancel_trade(self.tid)
        set_caller(PARTY_A)
        self.c.cancel_trade(self.tid)
        self.assertEqual(trade(self.c, self.tid)["status"], "cancelled")
        self.assertEqual(int(self.c.get_pending_withdrawal(PARTY_A)), 1000)

    def test_cancel_after_accept_rejected(self):
        self.accept(PARTY_B)
        set_caller(PARTY_A)
        with self.assertRaises(gl.vm.UserError):
            self.c.cancel_trade(self.tid)

    def test_evidence_deadline_covers_last_leg_grace(self):
        c = make_contract()
        tid = open_trade(c, grace=HOUR)
        t = trade(c, tid)
        self.assertEqual(t["evidence_deadline"], iso(3 * HOUR + HOUR + TwinLeg.EVIDENCE_WINDOW_SECONDS))


if __name__ == "__main__":
    unittest.main()
