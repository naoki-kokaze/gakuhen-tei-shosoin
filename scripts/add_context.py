#!/usr/bin/env python3
"""
add_context.py
ゴールドスタンダードCSVの各行に、コンテキストを付加する。

  context      : 同一<紙>内の全テキスト（条件B/C用）
  cross_context: 前後±n枚の近傍紙のフルテキスト・紙IDつき（条件D用）

Usage:
    python scripts/add_context.py           # context 列のみ更新
    python scripts/add_context.py --cross   # cross_context 列も追加（デフォルト±3枚）
    python scripts/add_context.py --cross --n 5

Output:
    outputs/gold_standard_sorted.csv  （上書き更新）
"""

import argparse
import csv
import re
from pathlib import Path

BASE_DIR    = Path(__file__).parent.parent
SOURCES_DIR = BASE_DIR / "sources" / "dai_xml_final2"
CSV_PATH    = BASE_DIR / "outputs" / "gold_standard_sorted.csv"

TARGET_FILES = {
    "dai12.xml": "utf-8",
    "dai13.xml": "utf-8-sig",
}

# ---------------------------------------------------------------------------
# XML 行インデックスの構築（extract_dates.py と同じ走査ロジック）
# ---------------------------------------------------------------------------

_TOKEN = re.compile(
    r"(<紙[^>]*>)"
    r"|(<BR\s+n=[\"']([^\"']*)[\"']\s*/>)"
    r"|(<[^>]+>)"
    r"|([^<]+)",
    flags=re.DOTALL,
)


def _紙_id(tag: str) -> str:
    for attr in ("kid", "did"):
        m = re.search(rf'{attr}=["\']([^"\']*)["\']', tag)
        if m:
            return f"{attr}:{m.group(1)}"
    return ""


def build_line_index(filename: str, encoding: str):
    """
    Returns:
        index:      {br_n: {"text": str, "紙_id": str}}
        紙_lines:  {紙_id: [br_n, ...]} — 紙ごとの行リスト（出現順）
        紙_order:  [紙_id, ...] — 紙の出現順リスト（重複なし）
    """
    file_path = SOURCES_DIR / filename
    xml_text  = file_path.read_text(encoding=encoding, errors="replace")
    xml_text  = re.sub(r"<!--.*?-->", "", xml_text, flags=re.DOTALL)

    index: dict[str, dict] = {}
    紙_lines: dict[str, list[str]] = {}
    紙_order: list[str] = []

    current_紙_id = ""
    buffer: list[str] = []

    for m in _TOKEN.finditer(xml_text):
        紙_tag, _, br_n, _, text = m.group(1), m.group(2), m.group(3), m.group(4), m.group(5)

        if 紙_tag:
            current_紙_id = _紙_id(紙_tag)
            if current_紙_id not in 紙_lines:
                紙_order.append(current_紙_id)
            buffer = []
        elif br_n is not None:
            line_text = "".join(buffer).strip()
            buffer = []
            if line_text:
                index[br_n] = {
                    "text":   line_text,
                    "紙_id": current_紙_id,
                }
                紙_lines.setdefault(current_紙_id, []).append(br_n)
        elif text:
            buffer.append(text)

    return index, 紙_lines, 紙_order


def build_all_indexes() -> dict:
    result = {}
    for filename, encoding in TARGET_FILES.items():
        print(f"[INFO] インデックス構築: {filename}")
        index, 紙_lines, 紙_order = build_line_index(filename, encoding)
        result[filename] = (index, 紙_lines, 紙_order)
    return result


# ---------------------------------------------------------------------------
# コンテキスト抽出
# ---------------------------------------------------------------------------

def get_context(file_indexes: dict, filename: str, br_n: str) -> str:
    """
    指定 br_n と同じ <紙> 内の全行テキストを返す。
    対象行は「★ 」プレフィックスで強調。紙の境界はまたがない。
    """
    if filename not in file_indexes:
        return ""
    index, 紙_lines, _ = file_indexes[filename]

    if br_n not in index:
        return ""

    紙_id = index[br_n]["紙_id"]
    keys_in_紙 = 紙_lines.get(紙_id, [])

    lines = []
    for key in keys_in_紙:
        text = index[key]["text"]
        if key == br_n:
            lines.append(f"★ {text}")
        else:
            lines.append(f"　 {text}")

    return "\n".join(lines)


def get_cross_context(file_indexes: dict, filename: str, br_n: str, n: int = 3) -> str:
    """
    対象行の紙を中心に前後±n枚の近傍紙のフルテキストを返す。
    各紙は紙IDと距離（前N枚/後N枚）を見出しとして区切る。
    同一紙は除外（get_context で提供済み）。
    """
    if filename not in file_indexes:
        return ""
    index, 紙_lines, 紙_order = file_indexes[filename]

    if br_n not in index:
        return ""

    target_紙_id = index[br_n]["紙_id"]
    try:
        target_idx = 紙_order.index(target_紙_id)
    except ValueError:
        return ""

    start = max(0, target_idx - n)
    end   = min(len(紙_order) - 1, target_idx + n)

    parts = []
    for i in range(start, end + 1):
        p_id = 紙_order[i]
        if p_id == target_紙_id:
            continue
        distance  = i - target_idx
        direction = "前" if distance < 0 else "後"
        parts.append(f"--- [{p_id}]（{direction}{abs(distance)}枚） ---")
        for key in 紙_lines.get(p_id, []):
            parts.append(index[key]["text"])

    return "\n".join(parts)


# ---------------------------------------------------------------------------
# メイン処理
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(description="ゴールドスタンダードCSVにコンテキスト列を付加する")
    parser.add_argument(
        "--cross", action="store_true",
        help="cross_context 列を生成する（前後±n枚の近傍紙フルテキスト）",
    )
    parser.add_argument(
        "--n", type=int, default=3,
        help="近傍紙の枚数（デフォルト: 3）",
    )
    args = parser.parse_args()

    file_indexes = build_all_indexes()
    rows = list(csv.DictReader(open(CSV_PATH, encoding="utf-8-sig")))

    for row in rows:
        row["context"] = get_context(file_indexes, row["file"], row["br_n"])
        if args.cross:
            row["cross_context"] = get_cross_context(
                file_indexes, row["file"], row["br_n"], n=args.n
            )

    fieldnames = [
        "id", "file", "紙_id", "br_n",
        "pattern_type", "matched_date", "line_text",
        "is_date", "correct_date", "confirmed", "determinability", "notes", "context",
    ]
    if args.cross:
        fieldnames.append("cross_context")

    with open(CSV_PATH, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)

    if args.cross:
        print(f"[DONE] context + cross_context（±{args.n}枚）を更新 → {CSV_PATH}")
    else:
        print(f"[DONE] context 列を紙単位に更新 → {CSV_PATH}")


if __name__ == "__main__":
    main()
