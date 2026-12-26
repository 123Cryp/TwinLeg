import json
import unittest

from _bootstrap import *

CREATED = iso(0)
D_A = 2 * HOUR


def L(**over):
    return m._validate_leg(json.dumps(leg_a(**over)), None, "a")


def LB(**over):
    return m._validate_leg(json.dumps(leg_b(**over)), None, "b")


def page(raw, url=None):
    leg_urls = {"evm": evm_url(), "btc": btc_url()}
    tx = m._parse_record(raw)
    url = url or leg_urls[tx["kind"]] if tx else url
    if tx and url == leg_urls[tx["kind"]]:
        url = evm_url(tx["hash"]) if tx["kind"] == "evm" else btc_url(tx["hash"])
    return {"url": url, "tx": tx, "content": ""}


def ev(leg, raws, grace=0, claimed=()):
    return m._leg_eval([page(r) for r in raws], leg, CREATED, grace, set(claimed))


class LegEvalEvm(unittest.TestCase):
    def test_exact_payment_on_time(self):
        r = ev(L(), [evm_tx(at=HOUR)])
        self.assertEqual(r["status"], "on_time")
        self.assertEqual(r["tx"], f"evm:{TXA}")

    def test_no_records_is_none(self):
        self.assertEqual(ev(L(), [])["status"], "none")

    def test_exactly_at_deadline_is_on_time(self):
        self.assertEqual(ev(L(), [evm_tx(at=D_A)])["status"], "on_time")

    def test_one_second_after_deadline_without_grace_is_not_proven(self):
        r = ev(L(), [evm_tx(at=D_A + 1)])
        self.assertEqual(r["status"], "none")
        self.assertEqual(r["lenient"], ["late"])

    def test_inside_grace_is_late(self):
        r = ev(L(), [evm_tx(at=D_A + 600)], grace=HOUR)
        self.assertEqual(r["status"], "late")

    def test_exactly_at_grace_end_is_late(self):
        self.assertEqual(ev(L(), [evm_tx(at=D_A + HOUR)], grace=HOUR)["status"], "late")

    def test_after_grace_is_lenient_only(self):
        r = ev(L(), [evm_tx(at=D_A + HOUR + 1)], grace=HOUR)
        self.assertEqual((r["status"], r["lenient"]), ("none", ["late"]))

    def test_before_trade_creation_does_not_count(self):
        c = m._leg_eval([page(evm_tx(at=-5))], L(), CREATED, 0, set())
        self.assertEqual(c["status"], "none")
        self.assertEqual(c["lenient"], [])

    def test_wrong_amount_inside_window_is_lenient_on_time(self):
        for value in ("999", "1001", "990"):
            r = ev(L(), [evm_tx(value=value, at=HOUR)])
            self.assertEqual((r["status"], r["lenient"]), ("none", ["on_time"]), value)

    def test_wrong_amount_in_grace_is_lenient_late(self):
        r = ev(L(), [evm_tx(value="999", at=D_A + 60)], grace=HOUR)
        self.assertEqual((r["status"], r["lenient"]), ("none", ["late"]))

    def test_wrong_amount_after_grace_is_ignored(self):
        r = ev(L(), [evm_tx(value="999", at=D_A + 2 * HOUR)], grace=HOUR)
        self.assertEqual((r["status"], r["lenient"]), ("none", []))

    def test_wrong_recipient_ignored(self):
        r = ev(L(), [evm_tx(to="0x" + "99" * 20)])
        self.assertEqual((r["status"], r["lenient"], r["seen"]), ("none", [], 0))

    def test_wrong_payer_ignored(self):
        self.assertEqual(ev(L(), [evm_tx(frm="0x" + "99" * 20)])["status"], "none")

    def test_empty_payer_accepts_any_sender(self):
        self.assertEqual(ev(L(payer=""), [evm_tx(frm="0x" + "99" * 20)])["status"], "on_time")

    def test_failed_transaction_ignored(self):
        self.assertEqual(ev(L(), [evm_tx(ok=False)])["status"], "none")

    def test_btc_record_cannot_prove_an_evm_leg(self):
        p = {"url": evm_url(), "tx": m._extract_btc(btc_tx()), "content": ""}
        self.assertEqual(m._leg_eval([p], L(), CREATED, 0, set())["status"], "none")

    def test_record_from_a_foreign_explorer_ignored(self):
        p = page(evm_tx())
        p["url"] = evm_url(host="other.example.com")
        self.assertEqual(m._leg_eval([p], L(), CREATED, 0, set())["status"], "none")

    def test_claimed_transaction_is_ignored(self):
        r = ev(L(), [evm_tx()], claimed={f"evm:{TXA}"})
        self.assertEqual(r["status"], "none")

    def test_second_record_can_prove_when_first_is_claimed(self):
        r = ev(L(), [evm_tx(TXA), evm_tx(TXA2)], claimed={f"evm:{TXA}"})
        self.assertEqual((r["status"], r["tx"]), ("on_time", f"evm:{TXA2}"))

    def test_on_time_beats_late(self):
        r = ev(L(), [evm_tx(TXA, at=D_A + 10), evm_tx(TXA2, at=HOUR)], grace=HOUR)
        self.assertEqual((r["status"], r["tx"]), ("on_time", f"evm:{TXA2}"))

    def test_native_leg_ignores_token_transfers(self):
        raw = evm_tx(value="0", to=USDT, token_transfers=[token_tt(value="1000", decimals="18", token=USDT)])
        self.assertEqual(ev(L(), [raw])["status"], "none")


class LegEvalToken(unittest.TestCase):
    def leg(self, **over):
        d = dict(token=USDT, decimals=6, symbol="USDT", amount="250500000")
        d.update(over)
        return L(**d)

    def raw(self, **over):
        return evm_tx(value="0", to=USDT, token_transfers=[token_tt(**over)])

    def test_exact_token_payment(self):
        self.assertEqual(ev(self.leg(), [self.raw()])["status"], "on_time")

    def test_wrong_token_contract_rejected(self):
        self.assertEqual(ev(self.leg(), [self.raw(token="0x" + "ee" * 20)])["status"], "none")

    def test_same_symbol_other_contract_rejected(self):
        self.assertEqual(ev(self.leg(), [self.raw(token="0x" + "ee" * 20, symbol="USDT")])["status"], "none")

    def test_token_payer_is_the_transfer_sender(self):
        self.assertEqual(ev(self.leg(), [self.raw(frm="0x" + "99" * 20)])["status"], "none")
        self.assertEqual(ev(self.leg(payer=""), [self.raw(frm="0x" + "99" * 20)])["status"], "on_time")

    def test_decimals_mismatch_rejected(self):
        raw = evm_tx(value="0", to=USDT, token_transfers=[token_tt(value="250500000", decimals="18")])
        self.assertEqual(ev(self.leg(), [raw])["status"], "none")

    def test_two_transfers_in_one_transaction_are_summed(self):
        tts = [token_tt(value="100000000"), token_tt(value="150500000")]
        raw = evm_tx(value="0", to=USDT, token_transfers=tts)
        self.assertEqual(ev(self.leg(), [raw])["status"], "on_time")

    def test_token_without_a_contract_never_matches(self):
        tt = token_tt()
        tt["token"].pop("address_hash")
        raw = evm_tx(value="0", to=USDT, token_transfers=[tt])
        self.assertEqual(ev(self.leg(), [raw])["status"], "none")

    def test_integer_amount_has_no_rounding(self):
        self.assertEqual(ev(self.leg(), [self.raw(value="250500001")])["status"], "none")
        self.assertEqual(ev(self.leg(), [self.raw(value="250499999")])["lenient"], ["on_time"])


class LegEvalBtc(unittest.TestCase):
    def test_exact_payment(self):
        self.assertEqual(ev(LB(), [btc_tx()])["status"], "on_time")

    def test_split_outputs_are_summed(self):
        raw = btc_tx(outs=((B_RECIPIENT, 20000), (B_RECIPIENT, 30000)))
        self.assertEqual(ev(LB(), [raw])["status"], "on_time")

    def test_wrong_amount_is_lenient(self):
        r = ev(LB(), [btc_tx(outs=((B_RECIPIENT, 49999),))])
        self.assertEqual((r["status"], r["lenient"]), ("none", ["on_time"]))

    def test_unconfirmed_ignored(self):
        self.assertEqual(ev(LB(), [btc_tx(confirmed=False)])["status"], "none")

    def test_payer_must_be_an_input(self):
        self.assertEqual(ev(LB(), [btc_tx(frm=("tb1q" + "q" * 38,))])["status"], "none")
        self.assertEqual(ev(LB(), [btc_tx(frm=("tb1q" + "q" * 38, B_PAYER))])["status"], "on_time")

    def test_late_inside_grace(self):
        self.assertEqual(ev(LB(), [btc_tx(at=3 * HOUR + 30)], grace=HOUR)["status"], "late")

    def test_evm_record_cannot_prove_btc_leg(self):
        p = {"url": btc_url(), "tx": m._extract_evm(evm_tx()), "content": ""}
        self.assertEqual(m._leg_eval([p], LB(), CREATED, 0, set())["status"], "none")


if __name__ == "__main__":
    unittest.main()
