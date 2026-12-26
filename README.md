# Hourly SOL/USDC Paper Trading Challenge

[![make.fun · u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc)
[![rank](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc/Mahgal/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc/rank.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc)
[![reward](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc/Mahgal/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc/reward.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc)

Entry for the make.fun bounty of the same name. Free entry,
verified from the official kit: `competition.yaml` carries no
`entry_fee` field and `RULES.txt` has no entry-fee section.

Buy the dip, only in an uptrend: z-score below -1.2 against
24h of closes with the trend not down more than 5% buys 18%
of equity; exits are mechanical (z back above +0.5, +4%
take-profit, -6% stop). A 15% momentum sleeve rotates every
12 bars to the strongest 12h performer, or holds cash when
even the leader is falling hard.

`python3 main.py` speaks bars-replay/v1 on stdin/stdout.
`python3 main.py --selftest` checks dip entry, take-profit
and stop on synthetic bars. Standard library only.

MIT licensed; see `LICENSE`.
