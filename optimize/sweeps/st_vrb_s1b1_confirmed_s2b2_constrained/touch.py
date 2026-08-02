"""
Grid search over the touch/VRB-zone parameter family. Run from the repo
root:

    python -m optimize.sweeps.st_vrb_s1b1_confirmed_s2b2_constrained.touch

This is a 3-param sweep:
  - st_touch_pct: ST-line touch distance for B2/S2
  - vrb_touch_pct: VRB boundary zone for B3/S3
  - bs2_vrb_touch_pct: extra B2/S2 constraint zone

The output keeps the full 3D result CSV, then renders bs2 slices as 2D
heatmaps so the parameter space stays readable.
"""

from pathlib import Path

from datasource.kline_loader import load_and_standardize_kline
from optimize.date_window import slice_with_lookback
from optimize.grid_search import run_grid_search
from optimize.visualize import (
    metric_higher_is_better,
    plot_bar_ranking,
    plot_best_by_param,
    plot_heatmap,
)
from strategy import build_enriched, get_strategy

STRATEGY_NAME = "st_vrb_s1b1_confirmed_s2b2_constrained"
INPUT_FILE = Path("market_info/zec/ZECUSDT_4h_Binance.csv")
OUTPUT_DIR = Path(f"output/optimize/{STRATEGY_NAME}/touch/zec-4h")

START_DATE = "2026-04-05"
END_DATE = None

FIXED_OVERRIDES = {
    "st_length": 24,
    "st_factor": 5.0,
    "vb_length": 24,
    "vb_mult": 2.5,
    "vb_atr_mult": 1,
    "use_short": True,
    "take_profit_pct": 0.05,
    "stop_loss_pct": 0.02,
}

PARAM_GRID = {
    "st_touch_pct": [round(0.01 * i, 2) for i in range(1, 11)],
    "vrb_touch_pct": [round(0.01 * i, 2) for i in range(1, 11)],
    "bs2_vrb_touch_pct": [round(0.01 * i, 2) for i in range(0, 11)],
}

METRICS = [
    "net_pnl_pct",
    "win_rate",
    "max_drawdown_pct",
    "sharpe_ratio",
    "profit_factor",
    "total_trades",
]

SLICE_METRICS = [
    "net_pnl_pct",
    "max_drawdown_pct",
    "profit_factor",
    "total_trades",
]

RANKING_METRICS = [
    "net_pnl_pct",
    "profit_factor",
    "sharpe_ratio",
    "max_drawdown_pct",
]

PARAM_COLS = [
    "st_touch_pct",
    "vrb_touch_pct",
    "bs2_vrb_touch_pct",
]


def _best_rows_by_param(results, group_param: str, metric: str):
    higher_is_better = metric_higher_is_better(metric)
    rows = []
    for group_value, group in results.groupby(group_param):
        scored = group.dropna(subset=[metric])
        if scored.empty:
            continue

        best_idx = scored[metric].idxmax() if higher_is_better else scored[metric].idxmin()
        row = scored.loc[best_idx].copy()
        row[f"selected_by_{metric}"] = group_value
        rows.append(row)

    if not rows:
        return results.iloc[0:0].copy()

    return (
        type(results)(rows)
        .sort_values(group_param)
        .reset_index(drop=True)
    )


def main() -> None:
    df = load_and_standardize_kline(INPUT_FILE)
    strategy = get_strategy(STRATEGY_NAME)

    enriched_full = build_enriched(df, strategy, FIXED_OVERRIDES)
    enriched_window = slice_with_lookback(
        enriched_full, start=START_DATE, end=END_DATE, lookback_bars=2
    )

    results = run_grid_search(
        enriched_window,
        strategy,
        PARAM_GRID,
        base_params=FIXED_OVERRIDES,
        rebuild_indicators=False,
        report_start=START_DATE,
    )

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    results_path = OUTPUT_DIR / f"{INPUT_FILE.stem}_touch_grid_results.csv"
    results.to_csv(results_path, index=False)
    print(f"Saved grid search results: {results_path}")

    slices_dir = OUTPUT_DIR / "slices_by_bs2"
    for bs2_value, slice_df in results.groupby("bs2_vrb_touch_pct"):
        for metric in SLICE_METRICS:
            heatmap_path = plot_heatmap(
                slice_df,
                x_param="st_touch_pct",
                y_param="vrb_touch_pct",
                metric=metric,
                out_path=slices_dir / f"{INPUT_FILE.stem}_{metric}_bs2_{bs2_value:.2f}_heatmap.png",
            )
            print(f"Saved bs2 slice heatmap: {heatmap_path}")

    best_dir = OUTPUT_DIR / "best_by_bs2"
    for metric in METRICS:
        best_rows = _best_rows_by_param(results, "bs2_vrb_touch_pct", metric)
        best_rows_path = best_dir / f"{INPUT_FILE.stem}_best_by_bs2_{metric}.csv"
        best_rows_path.parent.mkdir(parents=True, exist_ok=True)
        best_rows.to_csv(best_rows_path, index=False)
        print(f"Saved best-by-bs2 rows: {best_rows_path}")

        best_plot_path = plot_best_by_param(
            results,
            group_param="bs2_vrb_touch_pct",
            metric=metric,
            out_path=best_dir / f"{INPUT_FILE.stem}_best_by_bs2_{metric}.png",
        )
        print(f"Saved best-by-bs2 plot: {best_plot_path}")

    ranking_dir = OUTPUT_DIR / "rankings"
    for metric in RANKING_METRICS:
        ranked = results.sort_values(
            metric,
            ascending=not metric_higher_is_better(metric),
            na_position="last",
        ).head(30)
        ranking_csv_path = ranking_dir / f"{INPUT_FILE.stem}_top30_by_{metric}.csv"
        ranking_csv_path.parent.mkdir(parents=True, exist_ok=True)
        ranked.to_csv(ranking_csv_path, index=False)
        print(f"Saved top-30 rows: {ranking_csv_path}")

        ranking_plot_path = plot_bar_ranking(
            results,
            metric=metric,
            out_path=ranking_dir / f"{INPUT_FILE.stem}_top15_by_{metric}.png",
            top_n=15,
            param_cols=PARAM_COLS,
        )
        print(f"Saved top-15 ranking plot: {ranking_plot_path}")


if __name__ == "__main__":
    main()
