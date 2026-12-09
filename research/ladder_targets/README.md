# Take-profit ladder: 55–60¢ → 82¢, 61–68¢ → 87¢, 69–75¢ → 92¢ (2026-11-08)

The owner proposed the ladder above: a limit sell at the target, and holding to the end when the target is not reached.

## Data

Every 55–75¢ team in `../pre_match_model/market.json` (614 teams, Aug 2025 – Oct 2026).

- **Entry:** the pre-match price as a taker, with the fee.
- **Price path:** the team's in-game prices, one per minute from kickoff to 3 hours later (`paths.py`).
- **Exit:** the target is sold at the target price, with no fee, when the path reaches it. Otherwise the result is the resolution.

## Results (`test_ladder.py`, return per trade, 95% range)

Ladder − hold is the ladder's return minus holding's return on the same trade.

| Entry | n | Target reached | Hold to end | Ladder | Ladder − hold |
| - | - | - | - | - | - |
| 55–60¢ | 239 | 67% | +6.8% ±10.6 | −3.2% ±8.3 | **−9.9% ±5.3** |
| 61–68¢ | 252 | 69% | −2.6% ±9.2 | −7.8% ±7.6 | **−5.3% ±4.3** |
| 69–75¢ | 123 | 76% | +3.4% ±10.7 | −1.7% ±9.5 | **−5.0% ±3.8** |
| All | 614 | 70% | +2.3% ±6.0 | −4.8% ±4.9 | **−7.0% ±2.8** |

**How the ladder compares with holding:**

- The ladder wins more often: 71% of trades, against 65% for holding.
- It earns less, by 7 points per trade. The range excludes zero in every band.
- When a favourite reaches 82–92¢ during the game, it went on to win about 92% of the time. Selling at the target gives that up.

**Buying in-play at those levels is not an edge either.** Using the first price printed at or above the target, which is often after a jump: −0.3% ±3.7 at 82¢, +1.6% ±2.8 at 87¢, +1.0% ±2.2 at 92¢. Each is in noise, and the older and newer halves differ.

## Conclusion

Do not adopt the ladder for real money. Holding to the end remains better. Live confirmation, if wanted, belongs in the 70-match trial as a variant.
