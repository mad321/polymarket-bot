# Goals and the price: who is first? (2026-12-09)

`live_feed.py` keeps Polymarket's sports feed (live scores) and market feed (best bid/ask) open. For every goal in a watched game, it saves both teams' prices from 90 s before the score update to 90 s after.

`goals.json` holds 247 goals recorded between 2026-12-01 and 12-08, from the EPL, La Liga, the Champions League, the Bundesliga, Serie A and the Saudi league. `analyze.py` reads it. Time 0 is when the bot received the score from Polymarket's sports feed.

## Findings

137 goals moved the scoring team's price by at least 5¢; the rest came in already-decided games.

- **The price moves first, about a minute before the score feed.** Half of the price move happened 63 s before the score update (median; quartiles −77 s to −50 s). In 125 of the 137 goals, half the move was done before the feed reported the goal. In 0 of the 137 did the move happen 0–5 s after the feed. A strategy that reacts to a score feed — Polymarket's, or Google's — always arrives after the price has moved.
- **The jump is fast.** From 10% to 90% of the move took 9 s (median), and under 5 s in 49 goals. Live sports orders also wait about 3 s before matching.
- **Every favourite that conceded fell more than 20%.** For the 34 teams priced 50¢ or more, the drop was 40% (median). A −20% stop therefore sells after every goal conceded.
- **The stop fills well below −20%.** The first price printed under the −20% level was already 7.6 points of the pre-goal price lower (median), which means selling at about −28%. Worst cases: 56→28¢, 81→28¢, 82→33¢.
- **No rebound within a minute.** From 5 s after the jump to +75 s, the conceding team's price kept drifting down: −1¢ median, with 88 moves down and 7 up. Over the whole match, earlier work (`../ladder_targets`, `LESSONS.md`) found that holding beats selling.

## Conclusion

There is no in-play timing edge from score data. The −20% stop sells after every goal conceded, at about −28%, and many of those teams still win. This supports holding with a small stake, rather than a stop.
