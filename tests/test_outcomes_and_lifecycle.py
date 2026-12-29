import json
import unittest

from _bootstrap import *

PAGES_ON_TIME = {evm_url(): evm_tx(at=HOUR), btc_url(): btc_tx(at=2 * HOUR)}
URLS = [evm_url(), btc_url()]


class OutcomeTable(unittest.TestCase):
    def test_every_combination(self):
        expect = {
            ("on_time", "on_time"): "COMPLETED",
            ("on_time", "late"): "PARTIAL_B_LATE",
            ("late", "on_time"): "PARTIAL_A_LATE",
            ("late", "late"): "PARTIAL_BOTH_LATE",
            ("on_time", "none"): "BREACHED_B",
            ("late", "none"): "BREACHED_B",
            ("none", "on_time"): "BREACHED_A",
            ("none", "late"): "BREACHED_A",
            ("none", "none"): "UNDETERMINED",
        }
        for pair, outcome in expect.items():
            self.assertEqual(m._derive(*pair), outcome, pair)

    def test_every_outcome_is_reachable(self):
        got = {m._derive(a, b) for a in ("on_time", "late", "none") for b in ("on_time", "late", "none")}
        self.assertEqual(got, set(m.VALID_OUTCOMES))

    def test_admissible_for_clean_evidence_is_only_the_strict_outcome(self):
        ea = {"status": "on_time", "lenient": []}
        eb = {"status": "none", "lenient": []}
        self.assertEqual(m._admissible(ea, eb), ["BREACHED_B"])

    def test_admissible_widens_with_a_near_miss(self):
        ea = {"status": "on_time", "lenient": []}
        eb = {"status": "none", "lenient": ["on_time"]}
        self.assertEqual(m._admissible(ea, eb), ["BREACHED_B", "COMPLETED"])

    def test_admissible_with_two_lenient_legs(self):
        ea = {"status": "none", "lenient": ["on_time", "late"]}
        eb = {"status": "none", "lenient": ["late"]}
        adm = m._admissible(ea, eb)
        self.assertIn("UNDETERMINED", adm)
        self.assertIn("PARTIAL_B_LATE", adm)
        self.assertIn("PARTIAL_BOTH_LATE", adm)
        self.assertNotIn("COMPLETED", adm)

    def test_proven_legs_never_widen(self):
        ea = {"status": "late", "lenient": []}
        eb = {"status": "on_time", "lenient": []}
        self.assertEqual(m._admissible(ea, eb), ["PARTIAL_A_LATE"])

    def test_pair_for_prefers_the_strict_reading(self):
        ea = {"status": "on_time", "lenient": []}
        eb = {"status": "none", "lenient": ["on_time"]}
        self.assertEqual(m._pair_for("BREACHED_B", ea, eb), ("on_time", "none"))
        self.assertEqual(m._pair_for("COMPLETED", ea, eb), ("on_time", "on_time"))
        self.assertIsNone(m._pair_for("BREACHED_A", ea, eb))

    def test_leg_finality(self):
        leg = m._validate_leg(json.dumps(leg_a()), None, "a")
        self.assertTrue(m._leg_final({"status": "on_time"}, leg, 0, BASE))
        self.assertTrue(m._leg_final({"status": "late"}, leg, 0, BASE))
        self.assertFalse(m._leg_final({"status": "none"}, leg, 0, BASE + __import__("datetime").timedelta(seconds=2 * HOUR)))
        self.assertTrue(m._leg_final({"status": "none"}, leg, 0, BASE + __import__("datetime").timedelta(seconds=2 * HOUR + 1)))
        self.assertFalse(m._leg_final({"status": "none"}, leg, HOUR, BASE + __import__("datetime").timedelta(seconds=2 * HOUR + 1)))


class Scenario(unittest.TestCase):
    """Runs a whole trade to settlement for a pair of leg timings."""

    def run_trade(self, a_at, b_at, grace=HOUR, bps=1000, stake=1000, resolve_at=None, finalize=True):
        c = make_contract()
        tid = open_trade(c, stake=stake, grace=grace, bps=bps)
        pages = {}
        if a_at is not None:
            pages[evm_url()] = evm_tx(at=a_at)
        if b_at is not None:
            pages[btc_url()] = btc_tx(at=b_at)
        lock_with(c, tid, list(pages) or [evm_url()])
        late = 3 * HOUR + grace + TwinLeg.EVIDENCE_WINDOW_SECONDS + 1
        resolve(c, tid, {**{evm_url(): "Transaction not found"}, **pages}, resolve_at if resolve_at is not None else late)
        t = trade(c, tid)
        if finalize:
            set_now(int(resolve_at if resolve_at is not None else late) + 2 * DAY + 1)
            set_caller(STRANGER)
            c.finalize_unappealed(tid)
            t = trade(c, tid)
        return c, tid, t

    def paid(self, c):
        return int(c.get_pending_withdrawal(PARTY_A)), int(c.get_pending_withdrawal(PARTY_B))

    def test_completed_returns_both_stakes(self):
        c, tid, t = self.run_trade(HOUR, 2 * HOUR)
        self.assertEqual(t["final_outcome"], "COMPLETED")
        self.assertEqual(self.paid(c), (1000, 1000))

    def test_a_late_pays_penalty_to_b(self):
        c, tid, t = self.run_trade(2 * HOUR + 600, 2 * HOUR)
        self.assertEqual(t["final_outcome"], "PARTIAL_A_LATE")
        self.assertEqual(self.paid(c), (900, 1100))

    def test_b_late_pays_penalty_to_a(self):
        c, tid, t = self.run_trade(HOUR, 3 * HOUR + 600)
        self.assertEqual(t["final_outcome"], "PARTIAL_B_LATE")
        self.assertEqual(self.paid(c), (1100, 900))

    def test_both_late_cancel_out(self):
        c, tid, t = self.run_trade(2 * HOUR + 600, 3 * HOUR + 600)
        self.assertEqual(t["final_outcome"], "PARTIAL_BOTH_LATE")
        self.assertEqual(self.paid(c), (1000, 1000))

    def test_b_never_pays_breach_goes_to_a(self):
        c, tid, t = self.run_trade(HOUR, None)
        self.assertEqual(t["final_outcome"], "BREACHED_B")
        self.assertEqual(self.paid(c), (2000, 0))

    def test_a_never_pays_breach_goes_to_b(self):
        c, tid, t = self.run_trade(None, 2 * HOUR)
        self.assertEqual(t["final_outcome"], "BREACHED_A")
        self.assertEqual(self.paid(c), (0, 2000))

    def test_neither_pays_is_undetermined(self):
        c, tid, t = self.run_trade(None, None)
        self.assertEqual(t["final_outcome"], "UNDETERMINED")
        self.assertEqual(self.paid(c), (1000, 1000))

    def test_late_party_with_unpaid_counterparty_is_not_penalised(self):
        c, tid, t = self.run_trade(2 * HOUR + 600, None)
        self.assertEqual(t["final_outcome"], "BREACHED_B")
        self.assertEqual(self.paid(c), (2000, 0))

    def test_penalty_rounds_down(self):
        c, tid, t = self.run_trade(2 * HOUR + 600, 2 * HOUR, bps=333, stake=1001)
        self.assertEqual(self.paid(c), (1001 - 33, 1001 + 33))

    def test_zero_penalty_is_just_a_label(self):
        c, tid, t = self.run_trade(2 * HOUR + 600, 2 * HOUR, bps=0)
        self.assertEqual(t["final_outcome"], "PARTIAL_A_LATE")
        self.assertEqual(self.paid(c), (1000, 1000))

    def test_total_paid_always_equals_both_stakes(self):
        for a_at in (None, HOUR, 2 * HOUR + 600):
            for b_at in (None, 2 * HOUR, 3 * HOUR + 600):
                c, tid, t = self.run_trade(a_at, b_at)
                self.assertEqual(sum(self.paid(c)), 2000, (a_at, b_at))

    def test_settlement_is_recorded(self):
        c, tid, t = self.run_trade(HOUR, None)
        self.assertEqual(t["settlement"], {"a": "2000", "b": "0"})
        self.assertTrue(t["payout_settled"])

    def test_no_grace_means_a_late_payment_is_a_breach(self):
        c, tid, t = self.run_trade(2 * HOUR + 600, 2 * HOUR, grace=0)
        self.assertEqual(t["final_outcome"], "BREACHED_A")

    def test_withdraw_pays_the_ledger_once(self):
        c, tid, t = self.run_trade(HOUR, 2 * HOUR)
        reset_transfers()
        set_caller(PARTY_A)
        c.withdraw()
        self.assertEqual(gl.evm.transfers, [{"to": PARTY_A, "value": 1000}])
        with self.assertRaises(gl.vm.UserError):
            c.withdraw()


class PrematureResolution(unittest.TestCase):
    def setup_trade(self, pages, grace=HOUR):
        c = make_contract()
        tid = open_trade(c, grace=grace)
        lock_with(c, tid, URLS)
        return c, tid

    def test_both_on_time_resolves_before_any_deadline(self):
        c, tid = self.setup_trade(PAGES_ON_TIME)
        t = json.loads(resolve(c, tid, PAGES_ON_TIME, HOUR))
        self.assertEqual(t["tier1_outcome"], "COMPLETED")

    def test_missing_leg_before_its_deadline_cannot_be_resolved(self):
        pages = {evm_url(): evm_tx(at=HOUR), btc_url(): "Transaction not found"}
        c, tid = self.setup_trade(pages)
        with self.assertRaises(gl.vm.UserError):
            resolve(c, tid, pages, 2 * HOUR + 5)
        self.assertEqual(trade(c, tid)["status"], "evidence_locked")

    def test_missing_leg_inside_grace_cannot_be_resolved(self):
        pages = {evm_url(): evm_tx(at=HOUR), btc_url(): "Transaction not found"}
        c, tid = self.setup_trade(pages)
        with self.assertRaises(gl.vm.UserError):
            resolve(c, tid, pages, 3 * HOUR + 10)

    def test_missing_leg_after_grace_resolves_as_breach(self):
        pages = {evm_url(): evm_tx(at=HOUR), btc_url(): "Transaction not found"}
        c, tid = self.setup_trade(pages)
        t = json.loads(resolve(c, tid, pages, 4 * HOUR + TwinLeg.EVIDENCE_WINDOW_SECONDS + 1))
        self.assertEqual(t["tier1_outcome"], "BREACHED_B")

    def test_a_late_payment_is_ruled_only_after_the_evidence_window(self):
        pages = {evm_url(): evm_tx(at=2 * HOUR + 60), btc_url(): btc_tx(at=2 * HOUR)}
        c, tid = self.setup_trade(pages)
        with self.assertRaises(gl.vm.UserError):
            resolve(c, tid, pages, 2 * HOUR + 120)
        t = json.loads(resolve(c, tid, pages, 3 * HOUR + HOUR + TwinLeg.EVIDENCE_WINDOW_SECONDS + 1))
        self.assertEqual(t["tier1_outcome"], "PARTIAL_A_LATE")

    def test_resolve_needs_locked_evidence(self):
        c = make_contract()
        tid = open_trade(c)
        set_caller(STRANGER)
        with self.assertRaises(gl.vm.UserError):
            with FakeWeb({}):
                c.resolve_tier1(tid)

    def test_resolve_twice_rejected(self):
        c, tid = self.setup_trade(PAGES_ON_TIME)
        resolve(c, tid, PAGES_ON_TIME, HOUR)
        with self.assertRaises(gl.vm.UserError):
            resolve(c, tid, PAGES_ON_TIME, HOUR + 1)

    def test_unreadable_page_blocks_resolution_instead_of_declaring_a_breach(self):
        pages = {evm_url(): evm_tx(at=HOUR), btc_url(): RuntimeError("explorer down")}
        c, tid = self.setup_trade(pages)
        with self.assertRaises(gl.vm.UserError):
            resolve(c, tid, pages, 3 * HOUR + 60)
        self.assertEqual(trade(c, tid)["status"], "evidence_locked")

    def test_frozen_evidence_and_root_are_stored(self):
        c, tid = self.setup_trade(PAGES_ON_TIME)
        resolve(c, tid, PAGES_ON_TIME, HOUR)
        t = trade(c, tid)
        self.assertEqual(len(t["evidence_content"]), 2)
        self.assertTrue(m._frozen_intact(t["evidence_content"], t["evidence_content_root"]))

    def test_model_reading_is_stored_but_never_decides(self):
        c, tid = self.setup_trade(PAGES_ON_TIME)
        resolve(c, tid, PAGES_ON_TIME, HOUR, model={"note": "Both legs were paid.", "outcome": "BREACHED_A"})
        t = trade(c, tid)
        self.assertEqual(t["tier1_outcome"], "COMPLETED")
        self.assertEqual(t["tier1_reasoning"], "Both legs were paid.")

    def test_a_failing_model_does_not_block_resolution(self):
        c, tid = self.setup_trade(PAGES_ON_TIME)
        set_now(HOUR)
        set_caller(STRANGER)
        from unittest.mock import patch
        with FakeWeb(PAGES_ON_TIME):
            with patch.object(gl.nondet, "exec_prompt", side_effect=RuntimeError("model down")):
                c.resolve_tier1(tid)
        self.assertEqual(trade(c, tid)["tier1_outcome"], "COMPLETED")
        self.assertEqual(trade(c, tid)["tier1_reasoning"], "")


class FinalizeAndPaymentClaims(unittest.TestCase):
    def test_cannot_finalize_inside_the_appeal_window(self):
        c = make_contract()
        tid = open_trade(c)
        lock_with(c, tid, URLS)
        resolve(c, tid, PAGES_ON_TIME, HOUR)
        set_now(HOUR + 100)
        with self.assertRaises(gl.vm.UserError):
            c.finalize_unappealed(tid)

    def test_one_payment_settles_one_leg_of_one_trade(self):
        c = make_contract()
        t1 = open_trade(c)
        lock_with(c, t1, URLS)
        resolve(c, t1, PAGES_ON_TIME, HOUR)
        set_now(HOUR + TwinLeg.APPEAL_WINDOW_SECONDS + 1)
        c.finalize_unappealed(t1)
        t2 = open_trade(c)
        lock_with(c, t2, URLS)
        with self.assertRaises(gl.vm.UserError):
            resolve(c, t2, PAGES_ON_TIME, HOUR + 5)
        t = json.loads(resolve(c, t2, PAGES_ON_TIME, 3 * HOUR + TwinLeg.EVIDENCE_WINDOW_SECONDS + 1))
        self.assertEqual(t["tier1_outcome"], "UNDETERMINED")
        self.assertEqual(t["tier1_legs"]["a"]["status"], "none")

    def test_claims_are_recorded_per_leg(self):
        c = make_contract()
        tid = open_trade(c)
        lock_with(c, tid, URLS)
        resolve(c, tid, PAGES_ON_TIME, HOUR)
        self.assertEqual(c.payment_claims[f"evm:{TXA}"], f"{tid}:a")
        self.assertEqual(c.payment_claims[f"btc:{TXB}"], f"{tid}:b")

    def test_a_breached_leg_claims_nothing(self):
        c = make_contract()
        tid = open_trade(c)
        pages = {evm_url(): evm_tx(at=HOUR), btc_url(): "Transaction not found"}
        lock_with(c, tid, URLS)
        resolve(c, tid, pages, 3 * HOUR + TwinLeg.EVIDENCE_WINDOW_SECONDS + 1)
        self.assertEqual(list(c.payment_claims.keys()), [f"evm:{TXA}"])

    def test_trade_ten_does_not_clash_with_trade_one(self):
        c = make_contract()
        c.payment_claims[f"evm:{TXA}"] = "trade_10:a"
        self.assertEqual(c._claimed_by_others("trade_1", [{"tx": {"kind": "evm", "hash": TXA}}]), {f"evm:{TXA}"})
        self.assertEqual(c._claimed_by_others("trade_10", [{"tx": {"kind": "evm", "hash": TXA}}]), set())

    def test_a_late_proof_from_a_third_party_payer_is_ignored(self):
        c = make_contract()
        tid = open_trade(c)
        pages = {evm_url(): evm_tx(at=HOUR, frm="0x" + "99" * 20), btc_url(): btc_tx(at=2 * HOUR)}
        lock_with(c, tid, URLS)
        t = json.loads(resolve(c, tid, pages, 3 * HOUR + TwinLeg.EVIDENCE_WINDOW_SECONDS + 1))
        self.assertEqual(t["tier1_outcome"], "BREACHED_A")


if __name__ == "__main__":
    unittest.main()
