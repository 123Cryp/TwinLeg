import json
import unittest

from _bootstrap import *

ATTACKER_A = "0x" + "44" * 20
ATTACKER_B = "0x" + "55" * 20
URLS = [evm_url(), btc_url()]
ON_TIME = {evm_url(): evm_tx(at=HOUR), btc_url(): btc_tx(at=2 * HOUR)}


def create_as(c, who, party_b, a, b, value=1000):
    set_now(0)
    set_caller(who)
    return result_of(call_payable(c, "create_trade", value, party_b, "t", json.dumps(a), json.dumps(b), 0, 0, 1))


class LookAlikeTrade(unittest.TestCase):
    def test_a_stranger_cannot_open_a_trade_on_an_open_trades_recipient(self):
        c = make_contract()
        open_trade(c)
        r = create_as(c, ATTACKER_A, ATTACKER_B, leg_a(), leg_b(recipient="tb1q" + "z" * 38))
        self.assertFalse(r["ok"])
        self.assertIn("fresh receiving address", r["error"])
        self.assertEqual(r["refunded"], "1000")
        self.assertTrue(json.loads(c.get_accounting())["balanced"])

    def test_the_b_side_recipient_is_protected_too(self):
        c = make_contract()
        open_trade(c)
        r = create_as(c, ATTACKER_A, ATTACKER_B, leg_a(recipient="0x" + "cd" * 20), leg_b())
        self.assertFalse(r["ok"])

    def test_a_different_amount_does_not_get_around_it(self):
        c = make_contract()
        open_trade(c)
        r = create_as(c, ATTACKER_A, ATTACKER_B, leg_a(amount="999"), leg_b(recipient="tb1q" + "z" * 38))
        self.assertFalse(r["ok"])

    def test_the_real_payment_still_proves_the_real_trade(self):
        c = make_contract()
        tid = open_trade(c)
        create_as(c, ATTACKER_A, ATTACKER_B, leg_a(), leg_b(recipient="tb1q" + "z" * 38))
        lock_with(c, tid, URLS)
        t = json.loads(resolve(c, tid, ON_TIME, HOUR))
        self.assertEqual(t["tier1_outcome"], "COMPLETED")

    def test_anchor_frees_after_cancel(self):
        c = make_contract()
        tid = new_trade(c)
        set_caller(PARTY_A)
        c.cancel_trade(tid)
        self.assertTrue(create_as(c, PARTY_A, PARTY_B, leg_a(), leg_b())["ok"])

    def test_anchor_frees_when_an_unaccepted_trade_can_no_longer_be_accepted(self):
        c = make_contract()
        new_trade(c)
        set_now(2 * HOUR + 1)
        set_caller(ATTACKER_A)
        r = result_of(call_payable(c, "create_trade", 1000, ATTACKER_B, "t",
                                   json.dumps(leg_a(deadline=iso(5 * HOUR))), json.dumps(leg_b(deadline=iso(6 * HOUR))), 0, 0, 1))
        self.assertTrue(r["ok"], r)

    def test_anchor_held_while_the_outcome_is_still_appealable(self):
        c = make_contract()
        tid = open_trade(c)
        lock_with(c, tid, URLS)
        resolve(c, tid, ON_TIME, HOUR)
        self.assertFalse(create_as(c, PARTY_A, PARTY_B, leg_a(), leg_b())["ok"])
        set_now(HOUR + TwinLeg.APPEAL_WINDOW_SECONDS + 1)
        c.finalize_unappealed(tid)
        self.assertTrue(create_as(c, PARTY_A, PARTY_B, leg_a(), leg_b())["ok"])

    def test_two_legs_of_different_trades_with_own_recipients_coexist(self):
        c = make_contract()
        a, b = fresh_legs(1)
        open_trade(c)
        self.assertTrue(create_as(c, ATTACKER_A, ATTACKER_B, a, b)["ok"])


class ProofWindowIsNeverShortened(unittest.TestCase):
    def test_one_sided_evidence_cannot_lock_before_the_other_leg_is_final(self):
        c = make_contract()
        tid = open_trade(c, grace=HOUR)
        set_now(HOUR + 60)
        set_caller(PARTY_A)
        c.submit_evidence(tid, [evm_url()])
        for at in (2 * HOUR, 3 * HOUR + 1, 4 * HOUR + TwinLeg.EVIDENCE_WINDOW_SECONDS):
            set_now(at)
            with self.assertRaises(gl.vm.UserError):
                c.lock_evidence(tid)
        set_now(4 * HOUR + 30)
        set_caller(PARTY_B)
        c.submit_evidence(tid, [btc_url()])
        self.assertEqual(trade(c, tid)["status"], "evidence_locked")

    def test_a_late_but_in_grace_payment_can_still_be_filed(self):
        c = make_contract()
        tid = open_trade(c, grace=HOUR, bps=1000)
        set_now(HOUR + 60)
        set_caller(PARTY_A)
        c.submit_evidence(tid, [evm_url()])
        set_now(3 * HOUR + 50 * 60)
        set_caller(PARTY_B)
        c.submit_evidence(tid, [btc_url()])
        t = json.loads(resolve(c, tid, {evm_url(): evm_tx(at=HOUR), btc_url(): btc_tx(at=3 * HOUR + 40 * 60)}, 4 * HOUR + TwinLeg.EVIDENCE_WINDOW_SECONDS + 1))
        self.assertEqual(t["tier1_outcome"], "PARTIAL_B_LATE")

    def test_no_breach_ruling_before_the_unpaid_leg_is_final(self):
        c = make_contract()
        tid = open_trade(c, grace=HOUR)
        lock_with(c, tid, [evm_url()])
        pages = {evm_url(): evm_tx(at=HOUR)}
        for at in (HOUR + 60, 3 * HOUR, 4 * HOUR, 4 * HOUR + 1, 4 * HOUR + TwinLeg.EVIDENCE_WINDOW_SECONDS):
            with self.assertRaises(gl.vm.UserError):
                resolve(c, tid, pages, at)
        self.assertEqual(trade(c, tid)["status"], "evidence_locked")
        t = json.loads(resolve(c, tid, pages, 4 * HOUR + TwinLeg.EVIDENCE_WINDOW_SECONDS + 1))
        self.assertEqual(t["tier1_outcome"], "BREACHED_B")

    def test_early_lock_cannot_be_turned_into_an_early_void(self):
        c = make_contract()
        far = 20 * DAY
        tid = open_trade(c, a=leg_a(deadline=iso(far)), b=leg_b(deadline=iso(far + HOUR)))
        lock_with(c, tid, [evm_url()])
        set_caller(STRANGER)
        set_now(HOUR + TwinLeg.RESOLUTION_TIMEOUT_SECONDS + 1)
        with self.assertRaises(gl.vm.UserError):
            c.expire_unresolved(tid)
        set_now(far + HOUR + TwinLeg.EVIDENCE_WINDOW_SECONDS + 2 * TwinLeg.RESOLUTION_TIMEOUT_SECONDS + 1)
        c.expire_unresolved(tid)
        self.assertEqual(trade(c, tid)["final_outcome"], "UNDETERMINED")

    def test_unevidenced_close_waits_for_both_legs_and_the_window(self):
        c = make_contract()
        tid = open_trade(c, grace=HOUR)
        set_caller(STRANGER)
        set_now(4 * HOUR + TwinLeg.EVIDENCE_WINDOW_SECONDS)
        with self.assertRaises(gl.vm.UserError):
            c.expire_unevidenced(tid)

    def test_an_appeal_never_makes_a_proven_leg_unproven(self):
        c = make_contract()
        tid = open_trade(c)
        lock_with(c, tid, URLS)
        resolve(c, tid, {evm_url(): evm_tx(at=HOUR), btc_url(): btc_tx(at=2 * HOUR, outs=((B_RECIPIENT, 49999),))}, 3 * HOUR + TwinLeg.EVIDENCE_WINDOW_SECONDS + 1)
        ea, eb = c._eval_frozen(trade(c, tid))
        for outcome in m._admissible(ea, eb):
            self.assertIn(outcome, ("BREACHED_B", "COMPLETED"))


if __name__ == "__main__":
    unittest.main()
