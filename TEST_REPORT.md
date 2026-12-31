# TwinLeg test report

Everything here is a test on GenLayer Studio and public testnets. TwinLeg has not been audited.

## Offline tests

304 tests pass on each of `contract.py`, `contract_deploy.py` and `contract_testnet_deploy.py` (`python3 -m unittest discover -s tests`). They run against a stub of the GenLayer SDK, so they do not exercise real validators or real explorers. One of them replays 1,500 random call histories and checks that a party that paid on time is never ruled late or in breach.

## Live run 1: short-window build

Contract `0x55638fca25D82b38feAc290ebd938A7f71e9b03B` on GenLayer Studio, deployed from `contract_testnet_deploy.py`. The logic is the same as the final contract; only the time windows are shorter. Run on 29-31 December 2026 (UTC).

### trade_0: both legs paid on time

| Step | Result |
|---|---|
| `create_trade` with party B equal to party A | refused, 5 GEN credited back |
| `create_trade` by a third account on the same recipients | refused, 5 GEN credited back |
| `accept_trade` by party A | refused, 5 GEN credited back |
| `accept_trade` with 4 GEN instead of 5 | refused, 4 GEN credited back |
| `accept_trade` by party B with 5 GEN | accepted |
| `submit_evidence` with a link on `example.com` | error |
| `submit_evidence` by both parties | evidence locked |
| `resolve_tier1` | `COMPLETED`, both legs `on_time` |
| `appeal` when the evidence supports one outcome only | refused, 1 GEN credited back |
| `finalize_unappealed` after the appeal window | finalized, both stakes credited |

Payments: [leg A on Base Sepolia](https://base-sepolia.blockscout.com/tx/0x735e2254d48f01c5785635483edb92d80e8bcfb3dfffd8e50a49ebf9a744c025), [leg B on Ethereum Sepolia](https://eth-sepolia.blockscout.com/tx/0xbcf9680ad77667f44693f7debd56ca3f1e674292e311c65574a02e31afee5ed6).

### trade_1: leg B underpaid by 0.5%, breach, appeal and jury

| Step | Result |
|---|---|
| `resolve_tier1` before the deadline | error, no early breach |
| `resolve_tier1` after the evidence window | `BREACHED_B`; leg B is a near-miss, not a payment |
| `appeal` by party B with a 1 GEN bond | filed; admissible outcomes `BREACHED_B` and `COMPLETED` |
| `unstake_juror` by a juror in the pool | error, stake locked |
| `draw_jury` | 5 jurors drawn from drand round 6775877 |
| 5 `commit_vote` | recorded, votes hidden |
| `reveal_vote` with a vote that does not match the commit | error |
| 5 `reveal_vote` | 5 of 5 for `BREACHED_B` |
| `finalize_jury` | finalized `BREACHED_B`; 10 GEN credited to party A, 0 to party B, the bond shared by the jurors |
| `withdraw` by both parties | 25 GEN and 10 GEN paid out |

Payments: [leg A on Base Sepolia](https://base-sepolia.blockscout.com/tx/0x6d66ba14a9d55a1a50c05a1bb594692a5471d9e8846fd5528dc5ed19a2661515), [leg B on Ethereum Sepolia, 0.000000995 instead of 0.000001 ETH](https://eth-sepolia.blockscout.com/tx/0x729667a1126ccf40e0da2e6bc1ad8f2ea815b5b9c3fcd618b0f2faa5e62d90f9).

`get_accounting` was balanced at every checkpoint. After the withdrawals the contract held 11 GEN: 5 GEN of juror stakes and 6 GEN of pending withdrawals.

## Live run 2: final contract

Contract `0xAF2ed3F688F1fd7B9f2b253CED0C573afD867c71` on GenLayer Studio, deployed from `contract_deploy.py` with the real windows. Run on 31 December 2026 (UTC).

### trade_1: both legs paid on time

`resolve_tier1` ruled `COMPLETED` with both legs `on_time`. The appeal window ends on 2 January 2027 at 10:41 UTC; `finalize_unappealed` can be called from then on. The same call was run live in run 1.

Payments: [leg A on Base Sepolia](https://base-sepolia.blockscout.com/tx/0x7ddffe67baca40e071a2e9572f251b8d07beaf1c03883f657551b7e5279d306e), [leg B on Ethereum Sepolia](https://eth-sepolia.blockscout.com/tx/0x01114dcb31efa96ffab1ced80345fe44df728c5e5be446d45328c0af9f0fcbed).

### trade_0: acceptance limit

Party A created a swap whose leg A deadline was 11:45 UTC. Party B called `accept_trade` with 5 GEN less than 30 minutes before it. The contract refused and credited the 5 GEN back. Party A then called `cancel_trade` and got its stake credited.

After both trades `get_accounting` was balanced: 25 GEN held, of which 10 GEN escrow (trade_1), 5 GEN juror stakes and 10 GEN pending withdrawals.

## Live totals

| | Count |
|---|---|
| Transactions on the short-window contract | 41 |
| Transactions on the final contract at the time of this report | 14 |
| Refused payable calls, value credited back | 6 |
| Calls that had to fail and did | 4 |
| Real testnet payments read by validators | 6 |

## Not run live

These paths have offline tests only:

- a jury that overturns the first ruling, and the model check of the terms that goes with it
- late payments and the late penalty (`PARTIAL_*` outcomes)
- `BREACHED_A` and `UNDETERMINED`
- Bitcoin legs and token legs
- two required explorers per leg
- explorer outages, dead links and the recovery calls (`expire_*`)
- slashing of jurors

The app was checked in Chrome from 320 to 1440 px with sample data. The live steps above were made in GenLayer Studio, not through the app.
