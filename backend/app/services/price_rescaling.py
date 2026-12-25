"""Put prices from before a demerger, bonus or split on the scale of those after it.

Yahoo never adjusts old prices for a demerger, and carries some bonus issues,
splits and rights issues back only to 1 January of their year or a few sessions.
The 52-week high, the 200-day average and the longer returns then mix two price
levels for about a year: that December the stock page still had Vedanta, demerged
on 30 Apr 2026, 72% below its 52-week high, when it was 38% below.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

# NSE's price limits keep an opening price within 20% of the last close. In its
# official prices since 2010 (2 million stock-days) only corporate actions, first
# listings and 16 others, mostly fund units and stray prints, went past that. The
# extra 0.05 points are for rounding: VBL's limit-down open on 23 Mar 2020 reads
# as -20.0000028%.
MAX_OPEN_GAP = 0.2005

# Weekend days NSE traded on since 2010: Budgets, Diwali Muhurat trading, tests of
# its backup site. Yahoo leaves out most of them, so Monday can open two days'
# limits away from the last close it shows. Add the next one when NSE announces it.
WEEKEND_SESSIONS = np.array([
    "2010-02-06", "2012-01-07", "2012-03-03", "2012-04-28", "2012-09-08", "2013-05-11", "2013-11-03",
    "2014-03-22", "2015-02-28", "2016-10-30", "2019-10-27", "2020-02-01", "2020-11-14", "2023-11-12",
    "2024-01-20", "2024-03-02", "2024-05-18", "2025-02-01", "2026-02-01", "2026-11-08",
], dtype="datetime64[D]")


def one_bar_a_day(bars: pd.DataFrame) -> pd.DataFrame:
    """Daily bars, oldest first, with every day once: of two, the later stamp stays.

    Stored files hold days from two sources: Yahoo's chart stamps a day at its opening
    bell (03:45 UTC), yfinance at midnight. About half the days of Reliance and TCS were
    in there twice, so what counted as a year of prices was only six months.
    """
    again = bars["date"].dt.normalize().duplicated(keep="last")
    return bars[~again].reset_index(drop=True) if again.any() else bars


def rescale_history(bars: pd.DataFrame, volumes: bool = False) -> pd.DataFrame:
    """Daily bars (date, open, high, low, close, volume) with every price on today's scale.

    A bar starts a new scale when it opens further from the last close than trading
    can take it (MAX_OPEN_GAP) and closes nearer to that open than to the old price.
    That leaves alone a crash during the day, a limit-down open and a stray opening
    print. A session Yahoo is missing shows as a repeated price with no volume, or
    as no bar at all, so the limit grows with each session since the stock last traded.

    Prices before such a bar are multiplied by its open / the last close. The latest
    bars never change, so neither does any price the app shows. Without such a bar
    the frame comes back as it is, the same object.

    Volumes stay as they are: a split multiplies the shares traded, but after a
    demerger about as many change hands as before (0.8 times, over 46 since 2010),
    and prices alone cannot tell the two apart. `volumes=True` divides them by the
    same factor, as the sell list was tested.
    """
    open_, close = bars["open"].astype(float), bars["close"].astype(float)
    last = close.shift(1)
    step = open_ / last
    if not ((step > 1 + MAX_OPEN_GAP) | (step < 1 - MAX_OPEN_GAP)).any():
        return bars  # nearly every stock: no opening past a single session's limit
    day = bars["date"].dt.tz_localize(None).dt.normalize()
    traded = day.where(bars["volume"] > 0).ffill().shift(1).fillna(day)
    since, now = traded.to_numpy("datetime64[D]"), day.to_numpy("datetime64[D]")
    weekend = np.searchsorted(WEEKEND_SESSIONS, now) - np.searchsorted(WEEKEND_SESSIONS, since, side="right")
    sessions = np.busday_count(since, now).clip(min=1) + weekend.clip(min=0)
    beyond = (step > (1 + MAX_OPEN_GAP) ** sessions) | (step < (1 - MAX_OPEN_GAP) ** sessions)
    stayed = (close - open_).abs() < (close - last).abs()
    breaks = beyond & stayed & (open_ > 0) & (last > 0)
    if not breaks.any():
        return bars
    # Each bar is scaled by every break after it.
    scale = step.where(breaks, 1.0)[::-1].cumprod()[::-1].shift(-1, fill_value=1.0)
    rescaled = bars.assign(**{name: bars[name] * scale for name in ("open", "high", "low", "close")})
    return rescaled.assign(volume=bars["volume"] / scale) if volumes else rescaled
