import numpy as np
import pandas as pd

from .base import Strategy

DEFAULT_PARAMS = {
    "st_length": 20,
    "st_factor": 5.5,
    "vb_length": 24,
    "vb_mult": 2.5,
    "vb_atr_mult": 1,
    "use_short": True,
    "st_touch_pct": 0.04,
    "vrb_touch_pct": 0.04,
    "bs2_vrb_touch_pct": 0.04,
    "take_profit_pct": 0.05,
    "stop_loss_pct": 0.02,
}

# Pine uses syminfo.mintick as the VRB-range floor; market metadata is not
# available in this backtester, so keep the existing strategy convention.
_MIN_VRB_RANGE = 1e-7


def build_indicators(params: dict) -> list[dict]:
    return [
        {
            "name": "super_trend",
            "params": {
                "length": params["st_length"],
                "factor": params["st_factor"],
                "source": "close",
                "value_col": "st_value",
                "direction_col": "st_direction",
            },
        },
        {
            "name": "volatility_band",
            "params": {
                "length": params["vb_length"],
                "mult": params["vb_mult"],
                "atr_mult": params["vb_atr_mult"],
                "source": "close",
                "upper_col": "reversal_upper",
                "lower_col": "reversal_lower",
            },
        },
    ]


def generate_signals(df: pd.DataFrame, params: dict) -> pd.DataFrame:
    """
    Ported from
    pine_files/strategy/st_vrb_S1B1_confirmed_S2B2_constrained.txt.

    Relative to st_vrb_enhanced:
      - B1/S1 are not executed on their raw signal bar. They execute only
        when the next bar confirms momentum: B1 requires high > high[1],
        S1 requires low < low[1].
      - B2/S2 keep their original ST-touch trigger, but B2 is skipped near
        the upper VRB boundary and S2 is skipped near the lower VRB boundary.
        The boundary width is controlled by bs2_vrb_touch_pct.

    The execution convention follows the rest of this repo: a decision made
    from row[t] is filled on row[t+1], and the sparse `signal` column marks
    that fill bar.
    """
    out = df.copy()

    use_short = params.get("use_short", False)
    st_touch_pct = params["st_touch_pct"]
    vrb_touch_pct = params["vrb_touch_pct"]
    bs2_vrb_touch_pct = params["bs2_vrb_touch_pct"]
    take_profit_pct = params["take_profit_pct"]
    stop_loss_pct = params["stop_loss_pct"]

    st_dir = pd.to_numeric(out["st_direction"], errors="coerce").to_numpy(dtype=float)
    st_val = pd.to_numeric(out["st_value"], errors="coerce").to_numpy(dtype=float)
    vrb_upper = pd.to_numeric(out["reversal_upper"], errors="coerce").to_numpy(dtype=float)
    vrb_lower = pd.to_numeric(out["reversal_lower"], errors="coerce").to_numpy(dtype=float)
    close = pd.to_numeric(out["close"], errors="coerce").to_numpy(dtype=float)
    high = pd.to_numeric(out["high"], errors="coerce").to_numpy(dtype=float)
    low = pd.to_numeric(out["low"], errors="coerce").to_numpy(dtype=float)

    n = len(out)
    prev_st_dir = np.concatenate(([np.nan], st_dir[:-1]))
    prev_high = np.concatenate(([np.nan], high[:-1]))
    prev_low = np.concatenate(([np.nan], low[:-1]))

    bull_st = st_dir == -1
    bear_st = st_dir == 1

    main_buy = bull_st & (prev_st_dir == 1)
    main_sell = bear_st & (prev_st_dir == -1)

    with np.errstate(invalid="ignore", divide="ignore"):
        touch_blue = bull_st & (np.abs(low - st_val) / close <= st_touch_pct)
        touch_red = bear_st & (np.abs(high - st_val) / close <= st_touch_pct)

        vrb_range = np.maximum(vrb_upper - vrb_lower, _MIN_VRB_RANGE)
        vrb_ratio = (close - vrb_lower) / vrb_range
        touch_vrb_lower = vrb_ratio <= vrb_touch_pct
        touch_vrb_upper = vrb_ratio >= (1.0 - vrb_touch_pct)
        bs2_touch_vrb_lower = vrb_ratio <= bs2_vrb_touch_pct
        bs2_touch_vrb_upper = vrb_ratio >= (1.0 - bs2_vrb_touch_pct)

    long_reason = np.where(main_buy, 1, np.where(touch_blue, 2, np.where(touch_vrb_lower, 3, 0)))
    short_reason = np.where(main_sell, 1, np.where(touch_red, 2, np.where(touch_vrb_upper, 3, 0)))

    long_signal = long_reason > 0
    short_signal = short_reason > 0
    only_long_signal = long_signal & ~short_signal
    only_short_signal = short_signal & ~long_signal

    long_b1_triggered = only_long_signal & (long_reason == 1)
    short_s1_triggered = only_short_signal & (short_reason == 1)
    long_b1_confirmed = np.concatenate(([False], long_b1_triggered[:-1])) & (high > prev_high)
    short_s1_confirmed = np.concatenate(([False], short_s1_triggered[:-1])) & (low < prev_low)

    events: list[list[str]] = [[] for _ in range(n)]

    position = None  # "long" | "short" | None
    reference_price = np.nan
    will_close = False
    open_side = None  # "long" | "short" | None

    for i in range(n):
        if will_close and position is not None:
            events[i].append(f"{position}_exit")
            position = None
        if open_side is not None:
            events[i].append(f"{open_side}_entry")
            position = open_side

        will_close = False
        open_side = None

        c = close[i]
        has_long = position == "long"
        has_short = position == "short"
        has_none = position is None
        has_reference = not np.isnan(reference_price)

        long_stop = has_long and has_reference and c <= reference_price * (1 - stop_loss_pct)
        short_stop = has_short and has_reference and c >= reference_price * (1 + stop_loss_pct)
        long_take_profit = has_long and has_reference and c >= reference_price * (1 + take_profit_pct)
        short_take_profit = has_short and has_reference and c <= reference_price * (1 - take_profit_pct)

        if long_b1_confirmed[i]:
            if has_none or has_short:
                will_close = has_short
                open_side = "long"
            reference_price = c

        elif short_s1_confirmed[i]:
            if use_short:
                if has_none or has_long:
                    will_close = has_long
                    open_side = "short"
                reference_price = c
            elif has_long:
                will_close = True
                reference_price = np.nan

        elif only_long_signal[i] and long_reason[i] == 2 and not bs2_touch_vrb_upper[i]:
            if has_none or has_short:
                will_close = has_short
                open_side = "long"
            reference_price = c

        elif only_short_signal[i] and short_reason[i] == 2 and not bs2_touch_vrb_lower[i]:
            if use_short:
                if has_none or has_long:
                    will_close = has_long
                    open_side = "short"
                reference_price = c
            elif has_long:
                will_close = True
                reference_price = np.nan

        elif only_long_signal[i] and long_reason[i] == 3:
            if has_short:
                will_close = True
                reference_price = np.nan

        elif only_short_signal[i] and short_reason[i] == 3:
            if has_long:
                will_close = True
                reference_price = np.nan

        elif long_stop:
            will_close = True
            reference_price = np.nan

        elif short_stop:
            will_close = True
            reference_price = np.nan

        elif long_take_profit:
            will_close = True
            reference_price = np.nan

        elif short_take_profit:
            will_close = True
            reference_price = np.nan

    out["long_reason"] = long_reason
    out["short_reason"] = short_reason
    out["long_b1_confirmed"] = long_b1_confirmed
    out["short_s1_confirmed"] = short_s1_confirmed
    out["signal"] = [",".join(e) if e else np.nan for e in events]

    return out


STRATEGY = Strategy(
    name="st_vrb_s1b1_confirmed_s2b2_constrained",
    build_indicators=build_indicators,
    generate_signals=generate_signals,
    params=dict(DEFAULT_PARAMS),
)
