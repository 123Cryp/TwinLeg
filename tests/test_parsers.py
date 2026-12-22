import json
import unittest

from _bootstrap import *


class EvmParser(unittest.TestCase):
    def test_native_transfer(self):
        tx = m._extract_evm(evm_tx())
        self.assertEqual(tx["kind"], "evm")
        self.assertTrue(tx["ok"])
        self.assertEqual(tx["transfers"], [{"to": A_RECIPIENT, "froms": [A_PAYER], "raw": "1000", "decimals": 18,
                                            "symbol": "", "token": ""}])
        self.assertEqual(tx["ts"], iso(HOUR).replace("+00:00", "Z"))

    def test_token_transfer(self):
        tx = m._extract_evm(evm_tx(value="0", to=USDT, token_transfers=[token_tt()]))
        self.assertEqual(len(tx["transfers"]), 1)
        tr = tx["transfers"][0]
        self.assertEqual((tr["raw"], tr["decimals"], tr["symbol"], tr["token"]), ("250500000", 6, "usdt", USDT))
        self.assertEqual(tr["froms"], [A_PAYER])

    def test_failed_transaction_is_not_ok(self):
        self.assertFalse(m._extract_evm(evm_tx(ok=False))["ok"])

    def test_pending_status_is_not_ok(self):
        self.assertFalse(m._extract_evm(evm_tx(status="pending", result=None))["ok"])

    def test_not_a_record(self):
        for raw in ("", "text", "[]", "{}", json.dumps({"hash": "0x1"}), json.dumps({"message": "Not found"})):
            self.assertIsNone(m._extract_evm(raw))

    def test_volatile_confirmations_do_not_change_the_facts(self):
        a = m._extract_evm(evm_tx(confirmations=1))
        b = m._extract_evm(evm_tx(confirmations=90000))
        self.assertEqual(a, b)

    def test_hostile_values(self):
        tx = m._extract_evm(evm_tx(value="9" * 4000, token_transfers=5))
        self.assertEqual(tx["transfers"], [])
        big = [token_tt(value="9" * 4000)] * 50
        self.assertEqual(m._extract_evm(evm_tx(value="0", token_transfers=big))["transfers"], [])
        many = [token_tt()] * 50
        self.assertLessEqual(len(m._extract_evm(evm_tx(value="0", token_transfers=many))["transfers"]), 20)

    def test_negative_and_fractional_amounts_dropped(self):
        for v in ("-5", "1.5", "0x10", "١٢٣"):
            self.assertEqual(m._extract_evm(evm_tx(value=v))["transfers"], [])

    def test_timestamp_forms(self):
        self.assertEqual(m._extract_evm(evm_tx(timestamp=int(BASE.timestamp())))["ts"], BASE.isoformat())
        self.assertEqual(m._extract_evm(evm_tx(timestamp=int(BASE.timestamp()) * 1000))["ts"], BASE.isoformat())
        self.assertEqual(m._extract_evm(evm_tx(timestamp=None))["ts"], "")

    def test_zero_decimals_token_without_decimals_is_zero(self):
        tt = token_tt()
        tt["total"].pop("decimals")
        tt["token"].pop("decimals")
        self.assertEqual(m._extract_evm(evm_tx(value="0", token_transfers=[tt]))["transfers"][0]["decimals"], 0)

    def test_token_without_address_is_unknown(self):
        tt = token_tt()
        tt["token"].pop("address_hash")
        self.assertEqual(m._extract_evm(evm_tx(value="0", token_transfers=[tt]))["transfers"][0]["token"], "unknown")


class BtcParser(unittest.TestCase):
    def test_confirmed_payment(self):
        tx = m._extract_btc(btc_tx())
        self.assertTrue(tx["ok"])
        self.assertEqual(tx["kind"], "btc")
        self.assertEqual(tx["hash"], TXB)
        self.assertEqual(tx["transfers"][0]["raw"], "50000")
        self.assertEqual(tx["transfers"][0]["froms"], [B_PAYER])
        self.assertEqual(tx["ts"], iso(2 * HOUR))

    def test_unconfirmed_is_not_ok_and_has_no_time(self):
        tx = m._extract_btc(btc_tx(confirmed=False))
        self.assertFalse(tx["ok"])
        self.assertEqual(tx["ts"], "")

    def test_outputs_to_one_address_are_summed(self):
        tx = m._extract_btc(btc_tx(outs=((B_RECIPIENT, 20000), (B_RECIPIENT, 30000), ("tb1q" + "z" * 38, 5))))
        sums = {t["to"]: t["raw"] for t in tx["transfers"]}
        self.assertEqual(sums[B_RECIPIENT], "50000")

    def test_op_return_outputs_are_ignored(self):
        tx = m._extract_btc(btc_tx())
        self.assertEqual(len(tx["transfers"]), 1)

    def test_bech32_addresses_are_lowercased_base58_kept(self):
        tx = m._extract_btc(btc_tx(outs=(("TB1QABCDEFGHJKLMNPQRSTUVWXYZ023456789ACDEFG", 5), ("1BoatSLRHtKNngkdXEeobR76b53LETtpyT", 7))))
        tos = {t["to"] for t in tx["transfers"]}
        self.assertIn("tb1qabcdefghjklmnpqrstuvwxyz023456789acdefg", tos)
        self.assertIn("1BoatSLRHtKNngkdXEeobR76b53LETtpyT", tos)

    def test_not_a_record(self):
        for raw in ("Transaction not found", "{}", json.dumps({"txid": "x"}), json.dumps({"txid": "x", "vout": 5})):
            self.assertIsNone(m._extract_btc(raw))

    def test_hostile_values(self):
        raw = json.dumps({"txid": TXB, "status": {"confirmed": True, "block_time": 5},
                          "vin": 5, "vout": [{"scriptpubkey_address": B_RECIPIENT, "value": "9" * 4000},
                                             {"scriptpubkey_address": B_RECIPIENT, "value": -1}, "x"]})
        tx = m._extract_btc(raw)
        self.assertEqual(tx["transfers"], [])

    def test_parse_record_dispatches(self):
        self.assertEqual(m._parse_record(evm_tx())["kind"], "evm")
        self.assertEqual(m._parse_record(btc_tx())["kind"], "btc")
        self.assertIsNone(m._parse_record("<html>"))


class GatherPages(unittest.TestCase):
    def setUp(self):
        self.legs = {"a": m._validate_leg(json.dumps(leg_a()), None, "a"), "b": m._validate_leg(json.dumps(leg_b()), None, "b")}

    def gather(self, pages, urls):
        with FakeWeb(pages):
            return m._gather_pages(urls, self.legs)

    def test_record_is_frozen_as_canonical_facts(self):
        p = self.gather({evm_url(): evm_tx()}, [evm_url()])[0]
        self.assertEqual(p["content"], json.dumps(p["tx"], sort_keys=True))
        self.assertFalse(p["failed"])

    def test_volatile_fields_do_not_change_the_manifest(self):
        a = self.gather({evm_url(): evm_tx(confirmations=1)}, [evm_url()])
        b = self.gather({evm_url(): evm_tx(confirmations=2)}, [evm_url()])
        self.assertEqual(m._manifest(a), m._manifest(b))
        self.assertNotEqual(a[0]["full_content_sha256"], b[0]["full_content_sha256"])

    def test_fetch_error_marks_failed(self):
        p = self.gather({evm_url(): RuntimeError("down")}, [evm_url()])[0]
        self.assertTrue(p["failed"])
        self.assertIsNone(p["tx"])

    def test_empty_page_marks_failed(self):
        self.assertTrue(self.gather({evm_url(): "  "}, [evm_url()])[0]["failed"])

    def test_non_record_page_is_readable_but_not_evidence(self):
        p = self.gather({evm_url(): '{"message":"Not found"}'}, [evm_url()])[0]
        self.assertFalse(p["failed"])
        self.assertIsNone(p["tx"])

    def test_record_for_another_transaction_is_not_accepted(self):
        p = self.gather({evm_url(TXA): evm_tx(txid=TXA2)}, [evm_url(TXA)])[0]
        self.assertIsNone(p["tx"])

    def test_non_string_content_is_a_failure(self):
        with FakeWeb({evm_url(): None}):
            p = m._gather_pages([evm_url()], self.legs)[0]
        self.assertTrue(p["failed"])


if __name__ == "__main__":
    unittest.main()
