# TwinLeg

A dispute protocol for a two-leg cross-chain OTC swap, built as one GenLayer Intelligent Contract. Party A sends asset X on chain 1, party B sends asset Y on chain 2. Both legs are anchored on-chain when the trade is created, and each leg is proven in code from a structured explorer record. A model never decides whether a payment happened.

## How it works

1. Party A creates a trade and stakes GEN. The trade records both legs: chain, recipient, optional payer, token contract, exact amount in base units, a deadline per leg and the explorers whose records count.
2. Party B reviews both legs and matches the stake.
3. Each party sends its own payment on its own chain, then submits explorer record links.
4. Anyone resolves the trade. Validators fetch the records, freeze them, derive the status of both legs in code and must agree exactly.
5. Settlement follows a fixed table: both on time returns the stakes; one leg late moves a pre-agreed penalty; one leg missing after its grace window is a breach and the other party takes both stakes; neither leg proven returns the stakes.
6. Either party can appeal when the frozen evidence supports another outcome. A staked, commit-reveal jury votes only among outcomes the evidence supports.

Each recipient address can back only one open swap per asset, so nobody can claim your payment with a look-alike swap.

Outcomes: `COMPLETED`, `PARTIAL_A_LATE`, `PARTIAL_B_LATE`, `PARTIAL_BOTH_LATE`, `BREACHED_A`, `BREACHED_B`, `UNDETERMINED`.

## Files

| File | Purpose |
|---|---|
| `contract.py` | the documented contract |
| `contract_deploy.py` | the same logic with comments and docstrings stripped through the AST; deploy this one to GenLayer Studio |
| `contract_testnet_deploy.py` | the same logic with short windows (class `TwinLegTestnet`), for quick appeal tests |
| `tools/make_deploy.py` | builds both deploy files from `contract.py` (`--check` verifies they are current) |
| `index.html` | the app, one file, no build step |
| `tests/` | offline unit tests against a stub of the `genlayer` SDK |
| `TEST_REPORT.md` | live GenLayer Studio runs and offline test results |
| `ARCHITECTURE.md` | design, hardening notes and disclosed limitations |
| `.github/workflows/` | offline test workflow and the zip-unpack helper |

## Tests

```
python3 -m unittest discover -s tests -v
TL_CONTRACT=$PWD/contract_deploy.py python3 -m unittest discover -s tests
```

No package install is needed. The suite covers leg validation, URL rules, both record parsers, per-leg evaluation, the outcome table, settlement, finality, payment claims, validator agreement, recovery paths, the jury, accounting and source-level checks.

## Evidence formats

| Chain family | Evidence URL | Fields used |
|---|---|---|
| EVM (Blockscout v2) | `https://<host>/api/v2/transactions/<0x hash>` | `hash`, `status`, `result`, `timestamp`, `from.hash`, `to.hash`, `value`, `token_transfers[]` |
| Bitcoin (mempool.space) | `https://mempool.space[/signet]/api/tx/<txid>` | `txid`, `status.confirmed`, `status.block_time`, `vin[].prevout.scriptpubkey_address`, `vout[].scriptpubkey_address`, `vout[].value` |

## Deployment

Contract (GenLayer Studio): [`0xAF2ed3F688F1fd7B9f2b253CED0C573afD867c71`](https://explorer-studio.genlayer.com/address/0xAF2ed3F688F1fd7B9f2b253CED0C573afD867c71), deployed from `contract_deploy.py`.

App: https://123cryp.github.io/TwinLeg/ (uses this contract by default; `?contract=0x...` selects another one).

What was run live and what was only tested offline is listed in [TEST_REPORT.md](TEST_REPORT.md).

## License

MIT
