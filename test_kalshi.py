"""Kalshi vs Polymarket price gaps: offline (every network call is mocked)."""

import os
import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

os.environ["ENABLE_MONITOR"] = "0"

import kalshi_arb as k

NOW = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)
START = datetime(2026, 12, 13, 14, 0, tzinfo=timezone.utc)

K_RULES = ("If Arsenal wins the Arsenal vs Bournemouth professional EPL soccer game originally scheduled for "
           "Dec 13, 2026 after 90 minutes plus stoppage time (does not include extra time or penalties), then the "
           "market resolves to Yes.\nIf the game is cancelled or rescheduled to over 48 hours away, the market will "
           "resolve to a fair price in accordance with the rules.")
P_RULES = ("If Arsenal FC wins, this market will resolve to \"Yes\". Otherwise, this market will resolve to \"No\". "
           "If the game is canceled, does not start by Tuesday, December 15, 2026, 11:59 PM ET, or is abandoned with "
           "no official result by that time, this market will resolve to \"No\".\n"
           "This market refers only to the outcome within the first 90 minutes of regular play plus stoppage time.")


def k_market(suffix, name, bid, ask, bid_size=500, ask_size=500, rules=K_RULES):
    return {"ticker": f"KXEPLGAME-26DEC13ARSBOU-{suffix}", "yes_sub_title": name, "status": "active",
            "yes_bid_dollars": f"{bid:.4f}", "yes_ask_dollars": f"{ask:.4f}",
            "yes_bid_size_fp": str(bid_size), "yes_ask_size_fp": str(ask_size),
            "rules_primary": rules, "rules_secondary": ""}


def k_event(ars=(0.59, 0.60), bou=(0.16, 0.17), tie=(0.23, 0.24), ticker="KXEPLGAME-26DEC13ARSBOU"):
    return {"event_ticker": ticker, "title": "Arsenal vs Bournemouth",
            "markets": [k_market("ARS", "Arsenal", *ars), k_market("BOU", "Bournemouth", *bou),
                        k_market("TIE", "Tie", *tie)]}


def p_market(name, question, bid, ask, token):
    return {"sportsMarketType": "moneyline", "groupItemTitle": name, "question": question,
            "outcomes": json.dumps(["Yes", "No"]), "clobTokenIds": json.dumps([token, token + "-no"]),
            "bestBid": bid, "bestAsk": ask, "feesEnabled": True, "feeSchedule": {"rate": 0.05},
            "orderMinSize": 5, "description": P_RULES}


def p_event(ars=(0.59, 0.61), start=START, home="Arsenal FC", away="AFC Bournemouth", slug="epl-ars-bou-2026-12-13"):
    return {"slug": slug, "title": f"{home} vs. {away}", "startTime": start.isoformat().replace("+00:00", "Z"),
            "markets": [p_market(home, f"Will {home} win?", *ars, "tok-ars"),
                        p_market(f"Draw ({home} vs. {away})", "Draw?", 0.23, 0.24, "tok-draw"),
                        p_market(away, f"Will {away} win?", 0.17, 0.18, "tok-bou")]}


def book(bid=None, bid_size=0, ask=None, ask_size=0):
    return {"bids": [{"price": str(bid), "size": str(bid_size)}] if bid else [],
            "asks": [{"price": str(ask), "size": str(ask_size)}] if ask else []}


def games(kalshi_event=None, poly_event=None):
    kg = k.parse_kalshi_event(kalshi_event or k_event())
    pg = k.parse_poly_event(poly_event or p_event(), "epl")
    return kg, pg


class FeeTests(unittest.TestCase):
    def test_kalshi_fee_follows_its_schedule(self):
        self.assertAlmostEqual(k.kalshi_fee(0.5), 0.0175)       # $1.75 per 100 contracts at 50c
        self.assertAlmostEqual(k.kalshi_fee(0.1), 0.0063)       # $0.63 at 10c
        self.assertAlmostEqual(k.kalshi_fee(0.5, 0.5), 0.00875)  # a series multiplier

    def test_polymarket_fee_uses_the_market_rate(self):
        self.assertAlmostEqual(k.poly_fee(0.5, 0.05), 0.0125)
        self.assertEqual(k.poly_fee(0.5, 0), 0)


class ParseTests(unittest.TestCase):
    def test_kalshi_event_date_comes_from_the_ticker(self):
        self.assertEqual(k.event_date("KXEPLGAME-26DEC13ARSBOU"), datetime(2026, 12, 13).date())
        self.assertIsNone(k.event_date("KXEPLGAME-BADTICKER"))

    def test_kalshi_event_has_two_teams_and_a_tie(self):
        kg = k.parse_kalshi_event(k_event())
        self.assertEqual([t["name"] for t in kg["teams"]], ["Arsenal", "Bournemouth"])
        self.assertEqual(kg["tie"]["yes_ask"], 0.24)
        self.assertEqual(kg["teams"][0]["ask_size"], 500)

    def test_polymarket_event_has_home_draw_away(self):
        pg = k.parse_poly_event(p_event(), "epl")
        self.assertEqual(pg["markets"]["home"]["team"], "Arsenal FC")
        self.assertEqual(pg["markets"]["draw"]["token_id"], "tok-draw")
        self.assertEqual(pg["markets"]["away"]["fee_rate"], 0.05)

    def test_polymarket_event_without_three_moneylines_is_skipped(self):
        e = p_event()
        e["markets"] = e["markets"][:2]
        self.assertIsNone(k.parse_poly_event(e, "epl"))


class MatchTests(unittest.TestCase):
    def poly(self, home, away):
        return k.parse_poly_event(p_event(home=home, away=away), "lal")

    def kalshi(self, a, b):
        e = k_event()
        e["markets"][0]["yes_sub_title"], e["markets"][1]["yes_sub_title"] = a, b
        return k.parse_kalshi_event(e)

    def test_short_kalshi_names_find_the_polymarket_teams(self):
        for (a, b), (home, away) in [
                (("Lyon", "Marseille"), ("Olympique Lyonnais", "Olympique de Marseille")),
                (("Kocaeli", "Genclerbirligi"), ("Kocaelispor", "Gençlerbirliği SK")),
                (("Deportivo De La Coruna", "Bilbao"), ("RC Deportivo A Coruña", "Athletic Club")),
                (("Goztepe Izmir", "Konyaspor"), ("Göztepe SK", "Konyaspor"))]:
            kg, pg = self.kalshi(a, b), self.poly(home, away)
            sides = k.assign(kg["teams"], pg)
            self.assertEqual(sorted(sides.values()), ["away", "home"], (a, b))
            self.assertEqual(sides[kg["teams"][0]["ticker"]], "home", (a, b))

    def test_a_derby_does_not_mix_up_the_two_teams(self):
        kg, pg = self.kalshi("Atletico", "Real Madrid"), self.poly("Real Madrid CF", "Club Atlético de Madrid")
        sides = k.assign(kg["teams"], pg)
        self.assertEqual(sides[kg["teams"][0]["ticker"]], "away")  # Atletico
        self.assertEqual(sides[kg["teams"][1]["ticker"]], "home")  # Real Madrid
        kg, pg = self.kalshi("Manchester City", "Manchester United"), self.poly("Manchester United FC", "Manchester City FC")
        sides = k.assign(kg["teams"], pg)
        self.assertEqual(sides[kg["teams"][0]["ticker"]], "away")

    def test_unclear_names_match_nothing(self):
        kg, pg = self.kalshi("Arsenal", "Chelsea"), self.poly("Arsenal FC", "AFC Bournemouth")
        self.assertIsNone(k.assign(kg["teams"], pg))

    def test_match_needs_the_same_date_and_one_game_only(self):
        kg = k.parse_kalshi_event(k_event())
        right = k.parse_poly_event(p_event(), "epl")
        later = k.parse_poly_event(p_event(start=START + timedelta(days=7), slug="later"), "epl")
        self.assertIs(k.match(kg, [later, right])[0], right)
        self.assertEqual(k.match(kg, [later]), (None, None))
        twin = k.parse_poly_event(p_event(slug="twin"), "epl")
        self.assertEqual(k.match(kg, [right, twin]), (None, None))  # two candidates: not clear-cut


class GapTests(unittest.TestCase):
    def test_no_alert_when_the_gap_is_smaller_than_both_fees(self):
        # Kalshi Yes at 60c, Polymarket Yes bid 62c: a 2c gap, fees about 2.9c.
        kg, pg = games(k_event(ars=(0.59, 0.60)), p_event(ars=(0.62, 0.63)))
        found, best = k.gaps(kg, pg, k.assign(kg["teams"], pg), 0.0)
        self.assertEqual(found, [])
        self.assertLess(best, 0)

    def test_alert_when_the_gap_beats_both_fees(self):
        # Kalshi Yes at 60c, Polymarket Yes bid 65c (No at 35c): 5c gap, fees 1.68c + 1.14c.
        kg, pg = games(k_event(ars=(0.59, 0.60)), p_event(ars=(0.65, 0.66)))
        found, _ = k.gaps(kg, pg, k.assign(kg["teams"], pg), 0.01)
        self.assertEqual(len(found), 1)
        gap = found[0]
        self.assertEqual((gap["outcome"], gap["yes_on"]), ("home", "kalshi"))
        self.assertAlmostEqual(gap["poly_price"], 0.35)
        self.assertAlmostEqual(gap["net"], 1 - 0.60 - 0.35 - 0.07 * 0.6 * 0.4 - 0.05 * 0.35 * 0.65)

    def test_the_other_direction_and_the_draw_are_compared_too(self):
        kg, pg = games(k_event(ars=(0.66, 0.67)), p_event(ars=(0.59, 0.60)))
        found, _ = k.gaps(kg, pg, k.assign(kg["teams"], pg), 0.01)
        self.assertEqual([(g["outcome"], g["yes_on"]) for g in found], [("home", "poly")])
        kg, pg = games(k_event(tie=(0.31, 0.32)))
        found, _ = k.gaps(kg, pg, k.assign(kg["teams"], pg), 0.01)
        self.assertEqual([(g["outcome"], g["yes_on"]) for g in found], [("draw", "poly")])

    def test_confirm_rereads_polymarket_and_needs_its_minimum_order(self):
        kg, pg = games(k_event(ars=(0.59, 0.60)), p_event(ars=(0.65, 0.66)))
        gap = k.gaps(kg, pg, k.assign(kg["teams"], pg), 0.01)[0][0]
        self.assertIsNone(k.confirm(gap, kg, book(bid=0.61, bid_size=100), 0.01))  # the bid fell: gap gone
        self.assertIsNone(k.confirm(gap, kg, book(bid=0.65, bid_size=3), 0.01))    # under the 5-share minimum
        ok = k.confirm(gap, kg, book(bid=0.65, bid_size=80), 0.01)
        self.assertEqual(ok["size"], 80)  # Polymarket's 80 < Kalshi's 500


class RuleTests(unittest.TestCase):
    def test_same_ninety_minutes_but_different_cancellation_is_flagged(self):
        flags = k.rule_flags(K_RULES, P_RULES, START.date(), START)
        self.assertEqual(len(flags), 1)
        self.assertIn("سعر عادل", flags[0])
        self.assertIn("«لا»", flags[0])

    def test_extra_time_on_one_side_is_flagged(self):
        kalshi = "If Arsenal advances, including extra time and penalties, the market resolves to Yes. fair price"
        flags = k.rule_flags(kalshi, P_RULES, START.date(), START)
        self.assertTrue(any("90 دقيقة" in f and "كالشي" in f for f in flags))

    def test_draw_market_cancellation_says_yes(self):
        draw = P_RULES.replace('this market will resolve to "No".\n', 'this market will resolve to "Yes".\n')
        flags = k.rule_flags(K_RULES, draw, START.date(), START)
        self.assertIn("«نعم»", flags[0])

    def test_missing_rules_and_other_dates_are_flagged(self):
        self.assertIn("لم أستطع", k.rule_flags("", P_RULES, START.date(), START)[0])
        flags = k.rule_flags(K_RULES, P_RULES, START.date() + timedelta(days=1), START)
        self.assertTrue(any("التاريخ" in f for f in flags))

    def test_a_late_kickoff_in_us_time_is_the_same_day(self):
        late = datetime(2026, 12, 14, 1, 0, tzinfo=timezone.utc)  # Dec 13, 8 pm in New York
        flags = k.rule_flags(K_RULES, P_RULES, START.date(), late)
        self.assertFalse(any("التاريخ" in f for f in flags))


class ScanTests(unittest.TestCase):
    def setUp(self):
        k._sent.clear()
        k._resume["at"] = 0
        k._multipliers.clear()
        self.env = mock.patch.dict(os.environ, {"ARB_LEAGUES": "epl", "ARB_MIN_EDGE": "0.01"})
        self.env.start()
        self.addCleanup(self.env.stop)
        sleep = mock.patch.object(k.time, "sleep")
        sleep.start()
        self.addCleanup(sleep.stop)

    def run_scan(self, kalshi_event, poly_event, poly_book, now=NOW):
        def get(url, params=None, timeout=None):
            r = mock.Mock(status_code=200)
            if url.endswith("/series/KXEPLGAME"):
                r.json.return_value = {"series": {"fee_multiplier": 1}}
            elif url.endswith("/events") and "kalshi" in url:
                r.json.return_value = {"events": [kalshi_event], "cursor": ""}
            elif url.endswith("/events"):
                r.json.return_value = [poly_event]
            elif url.endswith("/book"):
                r.json.return_value = poly_book
            return r
        never = mock.Mock(side_effect=AssertionError("no orders: reading only"))
        sent = []
        with mock.patch.object(k.requests, "get", side_effect=get), \
                mock.patch.object(k.requests, "post", never), mock.patch.object(k.requests, "put", never), \
                mock.patch.object(k.requests, "delete", never):
            out = k.scan(now=now, send=lambda text: sent.append(text) or True)
        self.assertEqual(out, sent)
        return sent

    def test_a_gap_alerts_once_with_the_rule_difference(self):
        sent = self.run_scan(k_event(ars=(0.59, 0.60)), p_event(ars=(0.65, 0.66)), book(bid=0.65, bid_size=80))
        self.assertEqual(len(sent), 1)
        text = sent[0]
        self.assertIn("كالشي", text)
        self.assertIn("فوز Arsenal FC", text)
        self.assertIn("سعر عادل", text)          # the cancellation difference
        self.assertIn("البوت لا يشتري ولا يبيع", text)
        self.assertEqual(k.STATE["gaps_found"], 1)
        again = self.run_scan(k_event(ars=(0.59, 0.60)), p_event(ars=(0.65, 0.66)), book(bid=0.65, bid_size=80))
        self.assertEqual(again, [])  # same gap, within the cooldown

    def test_no_gap_no_alert(self):
        sent = self.run_scan(k_event(), p_event(), book(bid=0.59, bid_size=80))
        self.assertEqual(sent, [])
        self.assertEqual(k.STATE["matched"], 1)
        self.assertLess(k.STATE["best_net"], 0)

    def test_a_game_that_started_is_not_compared(self):
        sent = self.run_scan(k_event(ars=(0.59, 0.60)), p_event(ars=(0.65, 0.66)), book(bid=0.65, bid_size=80),
                             now=START + timedelta(minutes=5))
        self.assertEqual(sent, [])

    def test_rate_limit_ends_the_round_and_the_next_starts_there(self):
        with mock.patch.dict(os.environ, {"ARB_LEAGUES": "epl,lal,bun"}):
            calls = []

            def fetch_kalshi(series):
                calls.append(series)
                if series == "KXLALIGAGAME" and calls.count(series) == 1:
                    raise k.RateLimited("Kalshi 429")
                return []
            with mock.patch.object(k, "fetch_kalshi", side_effect=fetch_kalshi):
                k.scan(now=NOW, send=lambda t: True)
                self.assertEqual(calls, ["KXEPLGAME", "KXLALIGAGAME"])
                self.assertIn("429", k.STATE["last_error"])
                k.scan(now=NOW, send=lambda t: True)
                self.assertEqual(calls[2:], ["KXLALIGAGAME", "KXBUNDESLIGAGAME", "KXEPLGAME"])

    def test_off_switch(self):
        with mock.patch.dict(os.environ, {"KALSHI_ARB": "0"}), mock.patch.object(k.threading, "Thread") as thread:
            k.start()
        thread.assert_not_called()

    def test_the_module_has_no_way_to_trade(self):
        with open(k.__file__, encoding="utf-8") as f:
            source = f.read()
        for word in ("import trading", "/portfolio", "/orders", "requests.post", "requests.delete", "API_KEY"):
            self.assertNotIn(word, source)


if __name__ == "__main__":
    unittest.main()
