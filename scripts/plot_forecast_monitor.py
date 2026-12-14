"""Render bilingual holdout and replay charts from the Phase 5 final predictions CSV."""

import argparse
import csv
from collections import defaultdict
from datetime import date
from pathlib import Path
from statistics import mean

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager, ticker


DAY = date(2026, 1, 15)
FOREST, CLAY, INK, PAPER = "#1D4A35", "#A7422A", "#262626", "#F5EFE4"


def read_predictions(path):
    months = defaultdict(list)
    day_rows = []
    hours = set()
    with path.open(encoding="utf-8-sig", newline="") as source:
        for row in csv.DictReader(source):
            if row["split_name"] != "final_model" or row["region"] != "ISO-NE":
                continue
            day = date.fromisoformat(row["operating_date"])
            target = row["target_time_utc"]
            if target in hours:
                raise ValueError(f"Duplicate forecast hour: {target}")
            hours.add(target)
            actual = float(row["actual_mw"])
            official = float(row["official"])
            ridge = float(row["ridge_weather"])
            months[day.replace(day=1)].append((abs(actual - official), abs(actual - ridge)))
            if day == DAY:
                day_rows.append((int(row["local_hour"]), actual, official))
    if len(hours) != 8735 or len(months) != 12:
        raise ValueError("Expected the frozen 8,735-hour, twelve-month holdout.")
    day_rows.sort()
    if [hour for hour, *_ in day_rows] != list(range(24)):
        raise ValueError(f"Expected all 24 local hours for {DAY}.")
    return months, day_rows


def chart():
    fig, ax = plt.subplots(figsize=(6.6, 3.15), layout="constrained")
    fig.set_facecolor(PAPER)
    ax.set_facecolor(PAPER)
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.spines["bottom"].set_color("#A49F91")
    ax.tick_params(axis="both", length=0, pad=5, colors=INK)
    ax.grid(axis="y", color="#DAD2C2", linewidth=.7)
    ax.set_axisbelow(True)
    return fig, ax


def save(fig, ax, path):
    ax.legend(loc="lower left", bbox_to_anchor=(0, 1.02), ncol=2, frameon=False,
              handlelength=2.2, borderaxespad=0)
    fig.savefig(path, dpi=185)
    plt.close(fig)


def render(months, day_rows, out, lang):
    ko = lang == "ko"
    if ko:
        names = {font.name for font in font_manager.fontManager.ttflist}
        font = next((f for f in ("Malgun Gothic", "AppleGothic", "Noto Sans CJK KR",
                                 "NanumGothic") if f in names), None)
        if not font:
            raise ValueError("Install a Korean font such as Noto Sans CJK KR.")
        plt.rcParams["font.family"] = font
    else:
        plt.rcParams["font.family"] = "DejaVu Sans"
    plt.rcParams.update({"font.size": 11, "axes.unicode_minus": False})
    official_label = "공식 예보" if ko else "Official forecast"
    keys = sorted(months)
    baseline, candidate = zip(*[(mean(a for a, b in months[k]), mean(b for a, b in months[k]))
                                for k in keys])
    fig, ax = chart()
    ax.plot(range(12), baseline, "o-", color=FOREST, label=official_label, markersize=4)
    ax.plot(range(12), candidate, "s--", color=CLAY, markersize=3.5,
            label="기온 포함 Ridge" if ko else "Ridge with temperature")
    ax.set_xticks(range(12), [k.month for k in keys] if ko else [k.strftime("%b") for k in keys])
    ax.tick_params(axis="x", labelsize=9)
    ax.set_ylabel("평균 절대오차 (MW)" if ko else "Mean absolute error (MW)")
    ax.set_ylim(150, 510)
    ax.set_xlabel("운영월 · 2025.12–2026.11" if ko else "Operating month · Dec 2025–Nov 2026")
    save(fig, ax, out / f"monthly-mae.{lang}.png")

    hours, actual, official = zip(*day_rows)
    fig, ax = chart()
    ax.fill_between(hours, actual, official, color="#E2D8BA")
    ax.plot(hours, actual, color=INK, linewidth=2, label="최초 실측" if ko else "Original actual")
    ax.plot(hours, official, "--", color=FOREST, linewidth=2, label=official_label)
    ax.set_xticks([0, 4, 8, 12, 16, 20, 23])
    ax.set_xlabel("현지 시각 (미국 동부시간)" if ko else "Operating hour (US Eastern time)")
    ax.set_ylabel("전력 수요 (MW)" if ko else "Electricity demand (MW)")
    ax.yaxis.set_major_formatter(ticker.StrMethodFormatter("{x:,.0f}"))
    save(fig, ax, out / f"daily-replay.{lang}.png")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("predictions_csv", type=Path)
    parser.add_argument("output_directory", type=Path)
    args = parser.parse_args()
    args.output_directory.mkdir(exist_ok=True, parents=True)
    months, day_rows = read_predictions(args.predictions_csv)
    for language in ("en", "ko"):
        render(months, day_rows, args.output_directory, language)
