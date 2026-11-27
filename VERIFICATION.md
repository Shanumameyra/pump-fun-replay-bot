# Verification (27 Nov 2026, ~10:15 WIB)
- Competition: u-jackxyz72-pump-fun-replay-sprint-paper-bot-0b809122
- Title: Pump.fun Replay Sprint — Paper Bot, Real Ranking
- opensAt / publishedAt: 2026-11-24T04:49:16Z (in the past — verified via API)
- deadline: 2026-11-27T04:50:00Z (11:50 WIB)
- entryFeeUsd: null (FREE — verified via API; entryFeesUsd "0.00", potUsd "2.00")
- Account: @rapid-pika-70 ONLY. Wallet: 8QhbYm7kNGpZ2FsrtVL1unDtK2KE7pcKcfXRfnZKu4jr
- Kit: agent-fun/replay/v2, capital 10 SOL, max 5 open positions, max order 100 bps of real reserve,
  max 16 orders/batch, no shorts/leverage, latency 2 slots, fees 95+30 bps, base 5000 + priority 100000 lamports.
- Guardrails: >=20 distinct mints with >=0.01 SOL round trips, max drawdown <= 50%.
- Dev-window pilot scores (local sim): momentum -9.387 SOL (dd 0.95, FAILS guardrail),
  reversion -4.016 SOL (dd 0.489), sniper -0.490 SOL (dd 0.053). Base strategy: sniper pilot, tuned by grid.
- Grid (exits, 6 combos, kit sim): best tpBps 2500 / slBps 600 -> -0.4648 SOL.
- LOCAL HARNESS RESULT (Python engine port of kit sniper sim.ts, full dev dataset,
  run twice): net -0.464813 SOL, fills 848, coins 353, trips 353,
  qualifying round trips (>=0.01 SOL) 268, max drawdown 0.0518, failed tx 17,
  rejected {}. Matches the TS grid cell exactly (same fills/coins/net) -> port faithful.
  Guardrails met: 268 qualifying trips >> 20 coins, dd 5.2% <= 50%.
  Determinism: second run net identical, action logs byte-identical: True.
