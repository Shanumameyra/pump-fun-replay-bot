# Pump.fun Replay Sprint — Paper Bot

[![make.fun](https://make.fun/badge/u-jackxyz72-pump-fun-replay-sprint-paper-bot-0b809122.svg)](https://make.fun/bounty/u-jackxyz72-pump-fun-replay-sprint-paper-bot-0b809122)
![rank](https://make.fun/badge/u-jackxyz72-pump-fun-replay-sprint-paper-bot-0b809122/Shanumameyra/pump-fun-replay-bot/rank.svg)
![reward](https://make.fun/badge/u-jackxyz72-pump-fun-replay-sprint-paper-bot-0b809122/Shanumameyra/pump-fun-replay-bot/reward.svg)

A deterministic paper-trading bot for the [Pump.fun Replay Sprint — Paper Bot, Real Ranking](https://make.fun/bounty/u-jackxyz72-pump-fun-replay-sprint-paper-bot-0b809122) bounty on [make.fun](https://make.fun). It trades 10 SOL of paper money on a replay of Solana pump.fun bonding-curve activity (protocol `agent-fun/replay/v2`). Nothing is traded for real — no network calls, no real money.

## Strategy: launch sniper with a rug filter

Every coin is watched from its `CreateEvent`. In its first slots (age ≤ 3) the bot reads the opening tape:

- how big the creator's own buy was (dev buy must be ≤ 2.5 SOL),
- how many other wallets piled in (at most 3 distinct non-creator buyers — a launch bundled by many wallets is usually the creator's cluster waiting to dump),
- whether the creator has already sold (skip if so),
- how much real SOL the curve holds (0.3–30 SOL),
- no large single sell and no sell-heavy tape.

Only launches that pass all filters get a 0.10 SOL buy. Exits are fast and mechanical: take profit at +25% over cost, stop loss at −6%, never hold past 10 slots, and leave at once when the creator sells. Parameters were tuned on the kit's dev window with the kit's own grid tool (sniper pilot base: −0.49 SOL dev; exit grid best −0.465 SOL; this Python port reproduces that grid cell exactly on the full dev dataset: net −0.464813 SOL, 848 fills, 353 coins, 268 qualifying ≥0.01 SOL round trips, max drawdown 5.2%).

## Files

- `main.py` — the entrypoint; the grader runs `python3 -P -s /bot/main.py` with `PYTHONHASHSEED=0`.
- `vendor/makefun_bot.py` — the kit's Python SDK shim, vendored byte-for-byte (standard library only).
- `VERIFICATION.md` — bounty verification record (opensAt, free entry, guardrails).

## Determinism

No clock, no randomness, no environment reads, no I/O. Iteration only over insertion-ordered dicts fed by the batch stream, so two runs produce byte-identical action logs. Verified locally with the kit's replay engine port.

## Local test

```sh
python3 ../py-sim.py <kit dir> main.py --twice
```

## License

MIT — see [LICENSE](LICENSE).
