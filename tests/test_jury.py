import datetime as dt
import json
import unittest
from unittest.mock import patch

from _bootstrap import *

URLS = [evm_url(), btc_url()]
# A paid exactly and on time; B paid 49,999 sats instead of 50,000 inside the window.
NEAR_PAGES = {evm_url(): evm_tx(at=HOUR), btc_url(): btc_tx(at=2 * HOUR, outs=((B_RECIPIENT, 49999),))}
CLEAN_PAGES = {evm_url(): evm_tx(at=HOUR), btc_url(): btc_tx(at=2 * HOUR)}


def seconds_of(iso_text):
    return int((dt.datetime.fromisoformat(iso_text) - BASE).total_seconds())


RULED_AT = 4 * HOUR + TwinLeg.EVIDENCE_WINDOW_SECONDS + 1


class JuryBase(unittest.TestCase):
    PAGES = NEAR_PAGES

    def setUp(self):
        self.c = make_contract()
        register_jurors(self.c, 8)
        self.tid = open_trade(self.c, grace=HOUR, stake=1000)
        lock_with(self.c, self.tid, URLS)
        resolve(self.c, self.tid, self.PAGES, RULED_AT)
        self.t = trade(self.c, self.tid)

    def bond(self):
        return max(1, 1000 * 2000 // 10000)

    def appeal(self, caller=PARTY_B, value=None, at=None):
        set_now(at if at is not None else RULED_AT + 99)
        set_caller(caller)
        return result_of(call_payable(self.c, "appeal", self.bond() if value is None else value, self.tid))

    def appeal_and_draw(self):
        r = self.appeal()
        self.assertTrue(r["ok"], r)
        draw(self.c, self.tid)
        return trade(self.c, self.tid)

    def vote_all(self, votes, salt="s"):
        t = trade(self.c, self.tid)
        jury = t["jury"]
        now = seconds_of(t["jury"]["commit_deadline"])
        for addr, vote in votes.items():
            set_now(now - 10)
            set_caller(addr)
            self.c.commit_vote(self.tid, commit_hash(vote, salt, addr, self.tid))
        set_now(now + 10)
        for addr, vote in votes.items():
            set_caller(addr)
            self.c.reveal_vote(self.tid, vote, salt)
        return jury

    def finalize(self, model=None):
        t = trade(self.c, self.tid)
        set_now(seconds_of(t["jury"]["reveal_deadline"]) + 10)
        set_caller(STRANGER)
        with FakeWeb({}, model):
            return json.loads(self.c.finalize_jury(self.tid))

    def selected(self):
        return trade(self.c, self.tid)["jury"]["selected_jurors"]


class AppealRules(JuryBase):
    def test_tier1_outcome_is_the_strict_one(self):
        self.assertEqual(self.t["tier1_outcome"], "BREACHED_B")
        self.assertEqual(self.t["tier1_legs"]["b"]["lenient"], ["on_time"])

    def test_appeal_files_with_the_admissible_set(self):
        r = self.appeal()
        self.assertEqual(r["admissible"], ["BREACHED_B", "COMPLETED"])
        t = trade(self.c, self.tid)
        self.assertEqual(t["status"], "appeal_filed")
        self.assertEqual(len(t["appeal"]["eligible_pool"]), 8)

    def test_wrong_bond_is_refunded_not_reverted(self):
        before = int(self.c.get_pending_withdrawal(PARTY_B))
        r = self.appeal(value=self.bond() + 1)
        self.assertFalse(r["ok"])
        self.assertEqual(int(self.c.get_pending_withdrawal(PARTY_B)) - before, self.bond() + 1)
        self.assertEqual(trade(self.c, self.tid)["status"], "tier1_resolved")

    def test_stranger_cannot_appeal(self):
        self.assertFalse(self.appeal(caller=STRANGER)["ok"])

    def test_appeal_after_window_refunded(self):
        self.assertFalse(self.appeal(at=RULED_AT + TwinLeg.APPEAL_WINDOW_SECONDS + 1)["ok"])

    def test_not_enough_jurors_refunded(self):
        c = make_contract()
        register_jurors(c, 3)
        tid = open_trade(c, grace=HOUR)
        lock_with(c, tid, URLS)
        resolve(c, tid, NEAR_PAGES, RULED_AT)
        set_caller(PARTY_B)
        r = result_of(call_payable(c, "appeal", 200, tid))
        self.assertFalse(r["ok"])
        self.assertIn("Not enough staked jurors", r["error"])

    def test_parties_are_never_in_the_pool(self):
        c = make_contract()
        register_jurors(c, 6)
        for party in (PARTY_A, PARTY_B):
            set_caller(party)
            call_payable(c, "register_juror", 100)
        age_jurors(c)
        tid = open_trade(c, grace=HOUR)
        lock_with(c, tid, URLS)
        resolve(c, tid, NEAR_PAGES, RULED_AT)
        set_caller(PARTY_B)
        call_payable(c, "appeal", 200, tid)
        pool = [a.lower() for a, _ in trade(c, tid)["appeal"]["eligible_pool"]]
        self.assertNotIn(PARTY_A, pool)
        self.assertNotIn(PARTY_B, pool)

    def test_late_registered_jurors_are_not_eligible(self):
        c = make_contract()
        register_jurors(c, 5)
        tid = open_trade(c, grace=HOUR)
        set_now(100)
        set_caller(JURORS[9])
        call_payable(c, "register_juror", 100)
        self.assertEqual(c.count_eligible_jurors(tid), 5)

    def test_pool_holds_block_unstaking(self):
        self.appeal()
        set_caller(JURORS[0])
        with self.assertRaises(gl.vm.UserError):
            self.c.unstake_juror("1")

    def test_draw_waits_for_the_randomness_round(self):
        self.appeal()
        set_now(RULED_AT + 199)
        set_caller(STRANGER)
        with patch.object(gl.nondet.web, "render", return_value="{}"):
            with self.assertRaises(gl.vm.UserError):
                self.c.draw_jury(self.tid)

    def test_draw_selects_five_and_releases_the_pool(self):
        t = self.appeal_and_draw()
        self.assertEqual(t["status"], "appealed")
        self.assertEqual(len(set(t["jury"]["selected_jurors"])), 5)
        self.assertEqual(json.loads(self.c.jurors[JURORS[0].lower()]).get("pool_holds", 0), 0)

    def test_replay_matches_the_recorded_draw(self):
        self.appeal_and_draw()
        self.assertTrue(json.loads(self.c.verify_jury_selection(self.tid))["match"])

    def test_selection_depends_on_the_beacon(self):
        picks = set()
        for beacon in ("a", "b", "c", "d", "e", "f"):
            c = make_contract()
            register_jurors(c, 8)
            tid = open_trade(c, grace=HOUR)
            lock_with(c, tid, URLS)
            resolve(c, tid, NEAR_PAGES, RULED_AT)
            set_now(RULED_AT + 99)
            set_caller(PARTY_B)
            call_payable(c, "appeal", 200, tid)
            draw(c, tid, beacon)
            picks.add(tuple(sorted(trade(c, tid)["jury"]["selected_jurors"])))
        self.assertGreater(len(picks), 1)

    def test_nothing_to_appeal_when_evidence_is_clean(self):
        c = make_contract()
        register_jurors(c, 6)
        tid = open_trade(c, grace=HOUR)
        lock_with(c, tid, URLS)
        resolve(c, tid, CLEAN_PAGES, HOUR)
        set_caller(PARTY_B)
        r = result_of(call_payable(c, "appeal", 200, tid))
        self.assertFalse(r["ok"])
        self.assertIn("Nothing to appeal", r["error"])
        self.assertEqual(int(c.get_pending_withdrawal(PARTY_B)), 200)


class VotingRules(JuryBase):
    def setUp(self):
        super().setUp()
        self.appeal_and_draw()

    def test_only_admissible_votes_can_be_revealed(self):
        addr = self.selected()[0]
        t = trade(self.c, self.tid)
        set_now(seconds_of(t["jury"]["commit_deadline"]) - 10)
        set_caller(addr)
        self.c.commit_vote(self.tid, commit_hash("BREACHED_A", "s", addr, self.tid))
        set_now(seconds_of(t["jury"]["commit_deadline"]) + 10)
        with self.assertRaises(gl.vm.UserError):
            self.c.reveal_vote(self.tid, "BREACHED_A", "s")

    def test_unknown_vote_rejected(self):
        addr = self.selected()[0]
        t = trade(self.c, self.tid)
        set_now(seconds_of(t["jury"]["commit_deadline"]) - 10)
        set_caller(addr)
        self.c.commit_vote(self.tid, commit_hash("NOPE", "s", addr, self.tid))
        set_now(seconds_of(t["jury"]["commit_deadline"]) + 10)
        with self.assertRaises(gl.vm.UserError):
            self.c.reveal_vote(self.tid, "NOPE", "s")

    def test_unselected_cannot_commit(self):
        outsider = next(j for j in JURORS[:8] if j not in [s.lower() for s in self.selected()])
        set_caller(outsider)
        with self.assertRaises(gl.vm.UserError):
            self.c.commit_vote(self.tid, "a" * 64)

    def test_commit_must_be_sha256_hex(self):
        set_caller(self.selected()[0])
        with self.assertRaises(gl.vm.UserError):
            self.c.commit_vote(self.tid, "xyz")

    def test_double_commit_rejected(self):
        addr = self.selected()[0]
        set_caller(addr)
        self.c.commit_vote(self.tid, "a" * 64)
        with self.assertRaises(gl.vm.UserError):
            self.c.commit_vote(self.tid, "b" * 64)

    def test_commit_after_window_rejected(self):
        set_now(seconds_of(trade(self.c, self.tid)["jury"]["commit_deadline"]) + 1)
        set_caller(self.selected()[0])
        with self.assertRaises(gl.vm.UserError):
            self.c.commit_vote(self.tid, "a" * 64)

    def test_reveal_before_commit_window_closes_rejected(self):
        addr = self.selected()[0]
        set_caller(addr)
        self.c.commit_vote(self.tid, commit_hash("COMPLETED", "s", addr, self.tid))
        with self.assertRaises(gl.vm.UserError):
            self.c.reveal_vote(self.tid, "COMPLETED", "s")

    def test_wrong_salt_rejected(self):
        addr = self.selected()[0]
        t = trade(self.c, self.tid)
        set_now(seconds_of(t["jury"]["commit_deadline"]) - 10)
        set_caller(addr)
        self.c.commit_vote(self.tid, commit_hash("COMPLETED", "s", addr, self.tid))
        set_now(seconds_of(t["jury"]["commit_deadline"]) + 10)
        with self.assertRaises(gl.vm.UserError):
            self.c.reveal_vote(self.tid, "COMPLETED", "other")

    def test_a_copied_commit_cannot_be_revealed(self):
        a, b = self.selected()[:2]
        t = trade(self.c, self.tid)
        set_now(seconds_of(t["jury"]["commit_deadline"]) - 10)
        set_caller(a)
        h = commit_hash("COMPLETED", "s", a, self.tid)
        self.c.commit_vote(self.tid, h)
        set_caller(b)
        self.c.commit_vote(self.tid, h)
        set_now(seconds_of(t["jury"]["commit_deadline"]) + 10)
        set_caller(b)
        with self.assertRaises(gl.vm.UserError):
            self.c.reveal_vote(self.tid, "COMPLETED", "s")

    def test_salt_length_limit(self):
        addr = self.selected()[0]
        set_caller(addr)
        with self.assertRaises(gl.vm.UserError):
            self.c.reveal_vote(self.tid, "COMPLETED", "x" * 300)

    def test_finalize_before_reveal_window_closes_rejected(self):
        set_caller(STRANGER)
        with self.assertRaises(gl.vm.UserError):
            self.c.finalize_jury(self.tid)


class Tier2Outcomes(JuryBase):
    def setUp(self):
        super().setUp()
        self.appeal_and_draw()
        self.sel = self.selected()

    def test_verified_overturn_pays_the_new_outcome(self):
        self.vote_all({a: "COMPLETED" for a in self.sel})
        t = self.finalize()
        self.assertEqual(t["final_outcome"], "COMPLETED")
        self.assertTrue(t["jury"]["verification_passed"])
        self.assertEqual(int(self.c.get_pending_withdrawal(PARTY_A)), 1000)
        self.assertEqual(int(self.c.get_pending_withdrawal(PARTY_B)), 1000 + self.bond())

    def test_overturn_claims_the_near_miss_transaction(self):
        self.vote_all({a: "COMPLETED" for a in self.sel})
        t = self.finalize()
        self.assertEqual(t["payments"]["b"], f"btc:{TXB}")
        self.assertEqual(self.c.payment_claims[f"btc:{TXB}"], f"{self.tid}:b")

    def test_overturn_needs_the_terms_reading_to_support_it(self):
        self.vote_all({a: "COMPLETED" for a in self.sel})
        t = self.finalize(model={"supported": False})
        self.assertEqual(t["final_outcome"], "BREACHED_B")
        self.assertFalse(t["jury"]["verification_passed"])
        self.assertEqual(int(self.c.get_pending_withdrawal(PARTY_B)), self.bond())
        self.assertEqual(int(self.c.get_pending_withdrawal(PARTY_A)), 2000)

    def test_unverified_majority_slashes_nobody_for_disagreeing(self):
        votes = {a: "COMPLETED" for a in self.sel}
        votes[self.sel[0]] = "BREACHED_B"
        self.vote_all(votes)
        self.finalize(model={"supported": False})
        for addr in self.sel:
            self.assertEqual(json.loads(self.c.jurors[addr.lower()])["stake"], "100")

    def test_majority_for_the_strict_outcome_forfeits_the_bond_to_jurors(self):
        self.vote_all({a: "BREACHED_B" for a in self.sel})
        t = self.finalize()
        self.assertEqual(t["final_outcome"], "BREACHED_B")
        self.assertEqual(int(self.c.get_pending_withdrawal(PARTY_B)), 0)
        self.assertEqual(sum(int(self.c.get_pending_withdrawal(a)) for a in self.sel), self.bond())

    def test_strict_majority_needs_no_terms_reading(self):
        self.vote_all({a: "BREACHED_B" for a in self.sel})
        with patch.object(gl.nondet, "exec_prompt", side_effect=AssertionError("must not be called")):
            set_now(seconds_of(trade(self.c, self.tid)["jury"]["reveal_deadline"]) + 10)
            set_caller(STRANGER)
            self.c.finalize_jury(self.tid)
        self.assertEqual(trade(self.c, self.tid)["final_outcome"], "BREACHED_B")

    def test_minority_is_slashed_and_majority_rewarded(self):
        votes = {a: "COMPLETED" for a in self.sel}
        votes[self.sel[0]] = "BREACHED_B"
        self.vote_all(votes)
        self.finalize()
        self.assertEqual(json.loads(self.c.jurors[self.sel[0].lower()])["stake"], "90")
        self.assertEqual(sum(int(self.c.get_pending_withdrawal(a)) for a in self.sel), 10)
        self.assertEqual(json.loads(self.c.jurors[self.sel[0].lower()])["reputation"], -2)

    def test_tie_holds_tier1_and_returns_the_bond(self):
        a, b, c3, d, e = self.sel
        self.vote_all({a: "COMPLETED", b: "COMPLETED", c3: "BREACHED_B", d: "BREACHED_B"})
        t = self.finalize()
        self.assertEqual(t["final_outcome"], "BREACHED_B")
        self.assertEqual(int(self.c.get_pending_withdrawal(PARTY_B)), self.bond())

    def test_no_reveals_slashes_non_revealers_to_the_appellant(self):
        t = trade(self.c, self.tid)
        set_now(seconds_of(t["jury"]["commit_deadline"]) - 10)
        for addr in self.sel[:2]:
            set_caller(addr)
            self.c.commit_vote(self.tid, commit_hash("COMPLETED", "s", addr, self.tid))
        out = self.finalize()
        self.assertEqual(out["final_outcome"], "BREACHED_B")
        self.assertEqual(int(self.c.get_pending_withdrawal(PARTY_B)), self.bond() + 5 * 15)

    def test_jurors_are_unlocked_after_finalize(self):
        self.vote_all({a: "COMPLETED" for a in self.sel})
        self.finalize()
        for addr in self.sel:
            self.assertEqual(json.loads(self.c.jurors[addr.lower()])["locked_cases"], 0)
        set_caller(self.sel[0])
        self.c.unstake_juror("10")

    def test_accounting_balances_through_the_whole_appeal(self):
        self.assertTrue(json.loads(self.c.get_accounting())["balanced"])
        self.vote_all({a: "COMPLETED" for a in self.sel})
        self.finalize()
        self.assertTrue(json.loads(self.c.get_accounting())["balanced"])
        for addr in [PARTY_A, PARTY_B] + self.sel:
            pending = int(self.c.get_pending_withdrawal(addr))
            if pending:
                set_caller(addr)
                self.c.withdraw()
                self.c.balance = self.c.balance - u256(pending)
        self.assertTrue(json.loads(self.c.get_accounting())["balanced"])

    def test_tampered_frozen_evidence_fails_verification(self):
        self.vote_all({a: "COMPLETED" for a in self.sel})
        t = trade(self.c, self.tid)
        t["evidence_content"][1]["content"] = "tampered"
        self.c.trades[self.tid] = json.dumps(t, sort_keys=True)
        out = self.finalize()
        self.assertFalse(out["jury"]["verification_passed"])
        self.assertEqual(out["final_outcome"], "BREACHED_B")

    def test_claimed_near_miss_makes_the_overturn_inadmissible(self):
        self.c.payment_claims[f"btc:{TXB}"] = "trade_77:b"
        self.vote_all({a: "BREACHED_B" for a in self.sel})
        out = self.finalize()
        self.assertEqual(out["final_outcome"], "BREACHED_B")


class StuckAppeal(JuryBase):
    def test_stuck_before_the_draw_refunds_the_bond(self):
        self.appeal()
        set_now(RULED_AT + 99 + 10 * DAY)
        set_caller(STRANGER)
        self.c.expire_stuck_appeal(self.tid)
        t = trade(self.c, self.tid)
        self.assertEqual(t["final_outcome"], "BREACHED_B")
        self.assertEqual(int(self.c.get_pending_withdrawal(PARTY_B)), self.bond())
        self.assertEqual(json.loads(self.c.jurors[JURORS[0].lower()]).get("pool_holds", 0), 0)

    def test_stuck_after_the_draw_unlocks_jurors(self):
        self.appeal_and_draw()
        set_now(seconds_of(trade(self.c, self.tid)["jury"]["reveal_deadline"]) + 8 * DAY)
        set_caller(STRANGER)
        self.c.expire_stuck_appeal(self.tid)
        for addr in self.selected():
            self.assertEqual(json.loads(self.c.jurors[addr.lower()])["locked_cases"], 0)

    def test_not_stuck_yet_is_rejected(self):
        self.appeal()
        set_now(RULED_AT + TwinLeg.APPEAL_WINDOW_SECONDS + 10)
        set_caller(STRANGER)
        with self.assertRaises(gl.vm.UserError):
            self.c.expire_stuck_appeal(self.tid)


class JurorRegistry(unittest.TestCase):
    def setUp(self):
        self.c = make_contract()
        set_now(0)

    def test_register_and_top_up(self):
        set_caller(JURORS[0])
        call_payable(self.c, "register_juror", 5)
        call_payable(self.c, "register_juror", 7)
        self.assertEqual(json.loads(self.c.get_juror(JURORS[0]))["stake"], "12")

    def test_zero_stake_is_refunded_not_reverted(self):
        set_caller(JURORS[0])
        r = result_of(call_payable(self.c, "register_juror", 0))
        self.assertFalse(r["ok"])

    def test_unstake_bounds(self):
        set_caller(JURORS[0])
        call_payable(self.c, "register_juror", 5)
        for bad in ("0", "6", "-1"):
            with self.assertRaises(gl.vm.UserError):
                self.c.unstake_juror(bad)
        self.c.unstake_juror("5")
        self.assertEqual(int(self.c.get_pending_withdrawal(JURORS[0])), 5)

    def test_top_up_after_acceptance_removes_eligibility_for_that_trade(self):
        register_jurors(self.c, 5)
        tid = open_trade(self.c)
        self.assertEqual(self.c.count_eligible_jurors(tid), 5)
        set_now(100)
        set_caller(JURORS[0])
        call_payable(self.c, "register_juror", 1)
        self.assertEqual(self.c.count_eligible_jurors(tid), 4)


if __name__ == "__main__":
    unittest.main()
