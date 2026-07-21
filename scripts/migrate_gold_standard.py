#!/usr/bin/env python3
"""
migrate_gold_standard.py

gold_standard_annotated.csv を CONTENTSベース設計に移行する。

変更点:
  1. contents_id 列を追加（br_n の CONTENTS ユニット帰属を br 位置から判定）
  2. line_text 列を削除（紙境界で文字列が分断される問題の根本原因）
  3. context_excerpt 列を追加（CONTENTS全体テキストから前後40字の抜粋）
     → line_text より広い文脈が見え、紙境界分断の確認にも使える
  4. 手動修正 CORRECTIONS を適用（例: id=97 の紙境界分断修正）

Input:  outputs/gold_standard_annotated.csv
Output: outputs/gold_standard_contents.csv

Usage:
    python3 scripts/migrate_gold_standard.py
    python3 scripts/migrate_gold_standard.py --dry-run
"""

import argparse
import csv
import re
import sys
from pathlib import Path

# extract_dates.py の CONTENTS ユニット抽出関数を再利用
sys.path.insert(0, str(Path(__file__).parent))
from extract_dates import iter_contents_units

BASE_DIR = Path(__file__).parent.parent
SRC_DIR  = BASE_DIR / "sources" / "dai_xml_final2"
IN_CSV   = BASE_DIR / "outputs" / "gold_standard_annotated.csv"
OUT_CSV  = BASE_DIR / "outputs" / "gold_standard_contents.csv"

TARGET_FILES = {
    "dai12.xml": "utf-8",
    "dai13.xml": "utf-8-sig",
}

# 手動修正テーブル: id → {フィールド: 新しい値}
# 紙境界による表記分断など、ゴールドスタンダード作成時の誤記を修正する
CORRECTIONS = {
    "97": {
        "matched_date": "十七日",
        "correct_date": "天平宝字二年八月十七日",
        "notes": (
            "月次帳簿中の日付。「十」が前紙（kid:607060331末尾）で分断され、"
            "XML上は kid:607060341 の行が「七日」から始まるが、"
            "原本は「十七日」。紙境界による表記分断のため修正。"
        ),
    }
}

NEW_FIELDS = [
    "id", "file", "contents_id", "紙_id", "br_n",
    "pattern_type", "matched_date", "context_excerpt",
    "correct_date", "confirmed", "notes",
]

EXCERPT_WIDTH = 40


def build_contents_index(target_files: dict, src_dir: Path) -> dict:
    """
    {(filename, contents_id): unit} のインデックスを構築する。
    unit は iter_contents_units の返す dict（text, checkpoints を含む）。
    """
    index = {}
    for fname, enc in target_files.items():
        xml_text = (src_dir / fname).read_text(encoding=enc, errors="replace")
        for unit in iter_contents_units(xml_text, fname):
            index[(fname, unit["contents_id"])] = unit
    return index


def get_context_excerpt(unit: dict, br_n: str, matched_date: str,
                        width: int = EXCERPT_WIDTH) -> str:
    """
    CONTENTS テキストから br_n 周辺の context_excerpt を返す。

    優先順位:
      1. br_n チェックポイント付近の窓内に matched_date が直接見つかる
         → CONTENTS全体ではなく br_n 前後 width*3 文字の範囲に限定して検索
         （別の記事に同じ日付表現が出現しても誤ヒットしない）
      2. 見つからない場合（紙境界分断など） → 当該 BR の前後セグメントを表示
         （「十●　　七日」のように分断状況が見えるようにする）
    """
    text        = unit["text"]
    checkpoints = unit["checkpoints"]  # [(end_pos, br_n, pid), ...]

    # ── br_n の位置を先に特定（優先1・2 共通）──────────────────────────
    prev_end = 0
    this_end = None
    for end_pos, b, _ in checkpoints:
        if b == br_n:
            this_end = end_pos
            break
        prev_end = end_pos

    # ── 優先1: br_n セグメント付近の窓内で matched_date を検索 ───────────
    # ウィンドウは priority 2 と同じ範囲に限定し、離れた同日付表現への
    # 誤ヒット（紙境界分断ケースなど）を防ぐ
    if this_end is not None:
        win_lo = max(0, prev_end - width)
        win_hi = min(len(text), this_end + width // 2)
        window = text[win_lo:win_hi]
        rel = window.find(matched_date)
        if rel != -1:
            abs_pos = win_lo + rel
            lo = max(0, abs_pos - width)
            hi = min(len(text), abs_pos + len(matched_date) + width)
            return ("…" if lo > 0 else "") + text[lo:hi] + ("…" if hi < len(text) else "")

    # ── 優先2: BR セグメント境界を使って前後を表示 ──────────────────────
    if this_end is None:
        return ""

    # prev_end から width 文字前 〜 this_end から少し後まで
    lo = max(0, prev_end - width)
    hi = min(len(text), this_end + width // 2)
    return ("…" if lo > 0 else "") + text[lo:hi] + ("…" if hi < len(text) else "")


def build_br_to_contents_map(filename: str, encoding: str) -> dict:
    """
    br_n → contents_id のマッピングを構築する。
    CONTENTS ユニット外の BR は None を返す。

    CONTENTS タグはコメントアウト形式（<!--<CONTENTS ID="N">-->）のため、
    文字位置ベースで区間を構築して BR の帰属を判定する。
    """
    text = (SRC_DIR / filename).read_text(encoding=encoding, errors="replace")

    # CONTENTS の開始・終了位置を収集
    opens  = [
        (m.start(), int(m.group(1)))
        for m in re.finditer(r'<!--<CONTENTS ID="(\d+)">-->', text)
    ]
    closes = [m.start() for m in re.finditer(r'<!--</CONTENTS>-->', text)]

    # (start_pos, end_pos, contents_id) の区間リストを構築
    intervals = []
    ci = 0
    for open_pos, cid in opens:
        while ci < len(closes) and closes[ci] < open_pos:
            ci += 1
        if ci >= len(closes):
            break
        intervals.append((open_pos, closes[ci], cid))
        ci += 1

    # BR ごとに所属 CONTENTS を線形探索で判定
    br_map: dict[str, int | None] = {}
    for m in re.finditer(r'<BR\s+n="([^"]+)"\s*/>', text):
        pos  = m.start()
        br_n = m.group(1)
        cid  = None
        for start, end, c in intervals:
            if start <= pos <= end:
                cid = c
                break
        br_map[br_n] = cid

    return br_map


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true",
                        help="変換結果を表示するだけで出力ファイルを書かない")
    args = parser.parse_args()

    # 両ファイルの br_n → contents_id マッピングを構築
    br_map: dict[str, int | None] = {}
    for fname, enc in TARGET_FILES.items():
        print(f"[INFO] パース（BR-CONTENTSマップ）: {fname}")
        m = build_br_to_contents_map(fname, enc)
        br_map.update(m)
        n_in  = sum(v is not None for v in m.values())
        print(f"       BR 総数: {len(m)}  うち CONTENTS 帰属: {n_in}")

    # CONTENTSテキストインデックスを構築（context_excerpt 生成用）
    print("[INFO] CONTENTSテキストインデックス構築中…")
    contents_index = build_contents_index(TARGET_FILES, SRC_DIR)
    print(f"       CONTENTSユニット数: {len(contents_index)}")

    # 旧スキーマ読み込み
    rows_in = list(csv.DictReader(open(IN_CSV, encoding="utf-8-sig")))
    print(f"\n[INFO] 入力行数: {len(rows_in)}")

    rows_out = []
    for row in rows_in:
        gid  = row["id"]
        br_n = row["br_n"]
        cid  = br_map.get(br_n)

        # 手動修正を先に確定させてから context_excerpt を計算する
        matched = row["matched_date"]
        if gid in CORRECTIONS and "matched_date" in CORRECTIONS[gid]:
            matched = CORRECTIONS[gid]["matched_date"]

        # context_excerpt: CONTENTSテキストから前後 EXCERPT_WIDTH 文字
        unit    = contents_index.get((row["file"], cid)) if cid is not None else None
        excerpt = get_context_excerpt(unit, br_n, matched) if unit else ""

        new_row = {
            "id":              gid,
            "file":            row["file"],
            "contents_id":     str(cid) if cid is not None else "",
            "紙_id":           row["紙_id"],
            "br_n":            br_n,
            "pattern_type":    row["pattern_type"],
            "matched_date":    row["matched_date"],
            "context_excerpt": excerpt,
            "correct_date":    row.get("correct_date", ""),
            "confirmed":       row["confirmed"],
            "notes":           row.get("notes", ""),
        }

        # 手動修正の適用
        if gid in CORRECTIONS:
            for field, val in CORRECTIONS[gid].items():
                new_row[field] = val
            print(f"  [FIX] id={gid}: {list(CORRECTIONS[gid].keys())}")

        rows_out.append(new_row)

    # 統計
    no_contents = [r for r in rows_out if not r["contents_id"]]
    print(f"\n[STAT] CONTENTS 帰属なし: {len(no_contents)} 件")
    for r in no_contents:
        print(f"       id={r['id']:>3}  {r['br_n']}  ({r['pattern_type']})")

    if args.dry_run:
        print("\n[DRY-RUN] 出力ファイルを書かずに終了")
        return

    with open(OUT_CSV, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=NEW_FIELDS)
        w.writeheader()
        w.writerows(rows_out)

    print(f"\n[DONE] {len(rows_out)} 件 → {OUT_CSV}")


if __name__ == "__main__":
    main()
