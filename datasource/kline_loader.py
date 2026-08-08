from pathlib import Path
import re
import pandas as pd


KLINE_COLUMNS = [
    "datetime",
    "starttime",
    "symbol",
    "interval",
    "open",
    "high",
    "low",
    "close",
    "volume",
]


def load_and_standardize_kline(csv_path: str | Path) -> pd.DataFrame:
    csv_path = Path(csv_path)
    df = pd.read_csv(csv_path, sep=None, engine="python")

    required = ["starttime", "open", "high", "low", "close", "volume", "symbol", "interval"]
    if all(c in df.columns for c in required):
        return _standardize_binance_kline(df, csv_path)

    metatrader_required = ["<DATE>", "<TIME>", "<OPEN>", "<HIGH>", "<LOW>", "<CLOSE>"]
    if all(c in df.columns for c in metatrader_required):
        return _standardize_metatrader_kline(df, csv_path)

    missing = [c for c in required if c not in df.columns]
    mt_missing = [c for c in metatrader_required if c not in df.columns]
    raise ValueError(
        f"{csv_path} has unsupported kline CSV columns. "
        f"Missing Binance columns: {missing}; missing MetaTrader columns: {mt_missing}"
    )


def _standardize_binance_kline(df: pd.DataFrame, csv_path: Path) -> pd.DataFrame:
    df = df.copy()

    df["datetime"] = pd.to_datetime(df["starttime"], unit="ms")

    for col in ["open", "high", "low", "close", "volume"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    df = df.sort_values(["symbol", "interval", "starttime"]).reset_index(drop=True)

    return df[KLINE_COLUMNS]


def _standardize_metatrader_kline(df: pd.DataFrame, csv_path: Path) -> pd.DataFrame:
    df = df.copy()

    datetime_text = df["<DATE>"].astype(str) + " " + df["<TIME>"].astype(str)
    df["datetime"] = pd.to_datetime(datetime_text, format="%Y.%m.%d %H:%M:%S")

    df["open"] = pd.to_numeric(df["<OPEN>"], errors="coerce")
    df["high"] = pd.to_numeric(df["<HIGH>"], errors="coerce")
    df["low"] = pd.to_numeric(df["<LOW>"], errors="coerce")
    df["close"] = pd.to_numeric(df["<CLOSE>"], errors="coerce")

    volume_col = _metatrader_volume_col(df)
    df["volume"] = pd.to_numeric(df[volume_col], errors="coerce")

    df["symbol"] = _symbol_from_filename(csv_path)
    df["interval"] = _interval_from_filename(csv_path)
    df["starttime"] = df["datetime"].to_numpy(dtype="datetime64[ms]").astype("int64")

    df = df.sort_values(["symbol", "interval", "starttime"]).reset_index(drop=True)

    return df[KLINE_COLUMNS]


def _metatrader_volume_col(df: pd.DataFrame) -> str:
    if "<VOL>" in df.columns:
        vol = pd.to_numeric(df["<VOL>"], errors="coerce")
        if vol.notna().any() and vol.fillna(0).ne(0).any():
            return "<VOL>"

    if "<TICKVOL>" in df.columns:
        return "<TICKVOL>"

    if "<VOL>" in df.columns:
        return "<VOL>"

    raise ValueError("MetaTrader CSV missing volume columns: expected <TICKVOL> or <VOL>")


def _symbol_from_filename(csv_path: Path) -> str:
    return csv_path.stem.split("_", 1)[0]


def _interval_from_filename(csv_path: Path) -> str:
    parts = csv_path.stem.split("_")
    if len(parts) < 2:
        return "unknown"

    raw_interval = parts[1].lower()
    match = re.fullmatch(r"([mhdw])(\d+)", raw_interval)
    if match:
        unit, value = match.groups()
        return f"{value}{unit}"

    return raw_interval
