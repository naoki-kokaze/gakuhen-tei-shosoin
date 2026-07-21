#!/usr/bin/env python3
"""
sample_gold.py
date_patterns_sample.csv からゴールドスタンダード用に100件をサンプリングする。

比率:
    完全形     30件 (30%)
    略称形     20件 (20%)
    年省略形   25件 (25%)
    年月省略形  25件 (25%)

Usage:
    python scripts/sample_gold.py

Output:
    outputs/gold_standard_dates.csv
"""

import csv
import random
from pathlib import Path

# --- 設定 ---
BASE_DIR   = Path(__file__).parent.parent
INPUT_CSV  = BASE_DIR / "outputs" / "date_patterns_sample.csv"
OUTPUT_CSV = BASE_DIR / "outputs" / "gold_standard_dates.csv"

SAMPLE_PLAN = {
    "完全形":     30,
    "略称形":     20,
    "年省略形":   25,
    "年月省略形": 25,
}

RANDOM_SEED = 42  # 再現性のために固定


def main() -> None:
    # 入力読み込み
    all_rows: dict[str, list[dict]] = {pt: [] for pt in SAMPLE_PLAN}
    with open(INPUT_CSV, encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            pt = row["pattern_type"]
            if pt in all_rows:
                all_rows[pt].append(row)

    print("=== プール件数 ===")
    for pt, rows in all_rows.items():
        print(f"  {pt}: {len(rows)} 件")

    # サンプリング
    rng = random.Random(RANDOM_SEED)
    sampled: list[dict] = []
    for pt, n in SAMPLE_PLAN.items():
        pool = all_rows[pt]
        if len(pool) < n:
            print(f"[WARN] {pt} はプール({len(pool)})がサンプル数({n})を下回るため全件使用")
            chosen = pool[:]
        else:
            chosen = rng.sample(pool, n)
        sampled.extend(chosen)

    # ゴールドスタンダード用カラムを追加してシャッフル
    rng.shuffle(sampled)
    for i, row in enumerate(sampled, start=1):
        row["id"]            = i
        row["is_date"]       = ""   # アノテーション列: TRUE / FALSE
        row["correct_date"]  = ""   # 修正後の日付表記（必要なら）
        row["notes"]         = ""   # コメント欄

    # CSV 出力
    fieldnames = [
        "id", "file", "紙_id", "br_n",
        "pattern_type", "matched_date", "line_text",
        "is_date", "correct_date", "notes",
    ]
    with open(OUTPUT_CSV, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(sampled)

    print(f"\n[DONE] {len(sampled)} 件を出力 → {OUTPUT_CSV}")
    print("\n=== サンプリング結果 ===")
    from collections import Counter
    counts = Counter(r["pattern_type"] for r in sampled)
    for pt in SAMPLE_PLAN:
        print(f"  {pt}: {counts[pt]} 件")


if __name__ == "__main__":
    main()
