#!/usr/bin/env python3
"""
extract_dates.py — CONTENTSベース設計版（2026-05-26 改訂）

正倉院文書XML（dai12/dai13）から日付記述パターンをサンプル採取する。

【旧設計との違い】
  旧: 紙単位・BR行単位で処理 → 紙境界分断の日付（例:「十七日」が2枚に分断）を取りこぼし
  新: CONTENTSユニット単位でテキストを結合 → 紙境界をまたぐ日付も正しく検出

【出力スキーマ変更】
  追加: contents_id（CONTENTSユニットID）、context_excerpt（前後40字の抜粋）
  廃止: line_text（紙境界分断問題の根本原因）

Usage:
    python3 scripts/extract_dates.py

Output:
    outputs/date_patterns_sample.csv
"""

import csv
import re
import sys
from collections import Counter
from pathlib import Path

BASE_DIR    = Path(__file__).parent.parent
SOURCES_DIR = BASE_DIR / "sources" / "dai_xml_final2"
OUTPUTS_DIR = BASE_DIR / "outputs"
OUTPUT_CSV  = OUTPUTS_DIR / "date_patterns_sample.csv"

TARGET_FILES = {
    "dai12.xml": "utf-8",
    "dai13.xml": "utf-8-sig",
}

# ---------------------------------------------------------------------------
# 日付正規表現（旧設計と同じ）
# ---------------------------------------------------------------------------

_ERA = (
    r"(?:天平感宝|天平勝宝|天平宝字|天平神護|神護景雲|"
    r"大宝|慶雲|和銅|霊亀|養老|神亀|天平|天応|"
    r"宝亀|延暦|弘仁|天長|承和|"
    r"神護|勝宝|宝字|感宝|景雲)"
)
_YEAR  = r"[一二三四五六七八九十百千元]{1,4}年"
_MONTH = r"(?:閏)?[一二三四五六七八九十正]{1,3}月"
_DAY   = r"[一二三四五六七八九十廿卅朔晦]{1,3}日"

PATTERNS: list[tuple[str, re.Pattern]] = [
    ("完全形",     re.compile(rf"{_ERA}{_YEAR}{_MONTH}{_DAY}")),
    ("略称形",     re.compile(rf"{_YEAR}{_MONTH}{_DAY}")),
    ("年省略形",   re.compile(rf"{_MONTH}{_DAY}")),
    ("年月省略形", re.compile(rf"{_DAY}")),
]

_QUANTITY_SUFFIX = re.compile(r"[分程以内外来]")

# ---------------------------------------------------------------------------
# CONTENTSベーストークナイザー
#
# 旧版は冒頭で re.sub(r"<!--.*?-->", ...) を使いCONTENTS境界情報を消していた。
# 新版はCONTENTSコメントタグを最初の選択肢として認識し、情報を保持する。
# ---------------------------------------------------------------------------

_TOKEN = re.compile(
    r'<!--<CONTENTS\s+ID="(?P<cid>\d+)">-->'   # CONTENTS open  (named group: cid)
    r'|<!--</CONTENTS>-->'                       # CONTENTS close
    r'|<!--.*?-->'                               # その他コメント（読み飛ばし）
    r'|<紙(?P<紙_attr>[^>]*)>'                  # 紙 open        (named group: 紙_attr)
    r'|</紙>'                                    # 紙 close
    r'|<BR\s+n="(?P<br_n>[^"]*)"\s*/>'          # BR タグ        (named group: br_n)
    r'|<[^>]+>'                                  # その他タグ（読み飛ばし）
    r'|(?P<text>[^<]+)',                         # テキストノード (named group: text)
    flags=re.DOTALL,
)


def _紙_id_from_attr(attr: str) -> str:
    """<紙 kid="..." /> または <紙 did="..." /> の属性文字列から識別子を返す。"""
    for a in ("kid", "did"):
        m = re.search(rf'{a}=["\']([^"\']*)["\']', attr)
        if m:
            return f"{a}:{m.group(1)}"
    return ""


def iter_contents_units(xml_text: str, file_id: str):
    """
    CONTENTSユニット単位でテキストを結合し、BR位置チェックポイントと共に返す。

    紙タグをまたいでもバッファを継続するため、紙境界で分断された
    日付表現のうち、直接テキストが連続するケースは検出できる。

    【限界】紙境界に行頭マーク（「●　　」等）が挟まる場合、
    例:「十<BR/></紙><紙>●　　七日」のような構造では
    「十七日」としての検出は不可能。該当箇所はゴールドスタンダード
    作成時に人間が手動で確認・修正する必要がある（例: id=97）。

    紙タグ境界での余分な空白は除去して確実に接合する。

    Yields:
        {
            "file":        str,
            "contents_id": int,
            "text":        str,                          # CONTENTS全テキスト
            "checkpoints": [(end_pos, br_n, 紙_id), ...]  # BRの位置情報
        }
    """
    in_contents    = False
    current_cid    = None
    current_pid    = ""
    buf: list[str] = []
    checkpoints: list[tuple] = []
    at_paper_start = False   # 紙タグ直後フラグ（先頭空白の除去に使用）

    for m in _TOKEN.finditer(xml_text):
        cid_str = m.group("cid")
        紙_attr  = m.group("紙_attr")
        br_n    = m.group("br_n")
        text    = m.group("text")
        raw     = m.group(0)

        # ── CONTENTS open ──────────────────────────────────────────────────
        if cid_str is not None:
            if in_contents:
                yield _make_unit(file_id, current_cid, buf, checkpoints)
            in_contents    = True
            current_cid    = int(cid_str)
            buf            = []
            checkpoints    = []
            current_pid    = ""
            at_paper_start = False

        # ── CONTENTS close ─────────────────────────────────────────────────
        elif raw == "<!--</CONTENTS>-->":
            if in_contents:
                yield _make_unit(file_id, current_cid, buf, checkpoints)
            in_contents    = False
            current_cid    = None
            buf            = []
            checkpoints    = []

        # ── 紙 open ────────────────────────────────────────────────────────
        elif 紙_attr is not None:
            current_pid = _紙_id_from_attr(紙_attr)
            if in_contents and buf:
                # 前の紙のバッファ末尾の空白を除去して確実に接合する
                # （「…十\n」+「七日…」→「…十七日…」を実現する）
                buf[-1] = buf[-1].rstrip()
            at_paper_start = True

        # ── 紙 close ───────────────────────────────────────────────────────
        elif raw == "</紙>":
            pass  # バッファは継続（CONTENTSがまたがる可能性があるため）

        # ── BR タグ ────────────────────────────────────────────────────────
        elif br_n is not None:
            if in_contents:
                pos = sum(len(s) for s in buf)
                checkpoints.append((pos, br_n, current_pid))

        # ── テキストノード ─────────────────────────────────────────────────
        elif text is not None and in_contents:
            chunk = text
            if at_paper_start:
                chunk = chunk.lstrip()   # 紙直後の先頭空白を除去
                at_paper_start = False
            if chunk:
                buf.append(chunk)


def _make_unit(file_id: str, cid: int, buf: list, checkpoints: list) -> dict:
    return {
        "file":        file_id,
        "contents_id": cid,
        "text":        "".join(buf),
        "checkpoints": list(checkpoints),
    }


# ---------------------------------------------------------------------------
# 日付パターン検出・BR割り当て
# ---------------------------------------------------------------------------

def find_dates(text: str) -> list[tuple[str, str, int, int]]:
    """
    テキスト中の日付候補をすべて抽出する。
    長いパターン（完全形）に包含されるマッチは除外（重複排除）。

    Returns:
        list of (pattern_type, matched_text, start, end)
    """
    results: list[tuple[str, str, int, int]] = []
    for pattern_type, pat in PATTERNS:
        for m in pat.finditer(text):
            start, end = m.start(), m.end()
            after = text[end: end + 1]
            if _QUANTITY_SUFFIX.match(after):
                continue
            if not any(r_s <= start and end <= r_e for _, _, r_s, r_e in results):
                results.append((pattern_type, m.group(), start, end))
    return results


def find_br_for_pos(match_end: int, checkpoints: list[tuple]) -> tuple[str, str]:
    """
    マッチ末尾位置 match_end に対応する (br_n, 紙_id) を返す。

    チェックポイントはBRタグの時点でのバッファ長として記録されている。
    match_end がチェックポイントの end_pos 以下になる最初のBRに割り当てる。
    全チェックポイントを超える場合は最後のチェックポイントを使用。
    """
    for end_pos, br_n, pid in checkpoints:
        if match_end <= end_pos:
            return br_n, pid
    if checkpoints:
        return checkpoints[-1][1], checkpoints[-1][2]
    return "", ""


def make_excerpt(text: str, start: int, end: int, width: int = 40) -> str:
    """マッチ前後 width 文字のコンテキスト抜粋を返す。"""
    lo = max(0, start - width)
    hi = min(len(text), end + width)
    return ("…" if lo > 0 else "") + text[lo:hi] + ("…" if hi < len(text) else "")


# ---------------------------------------------------------------------------
# メイン処理
# ---------------------------------------------------------------------------

def main() -> None:
    OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
    rows: list[dict] = []

    for filename, encoding in TARGET_FILES.items():
        file_path = SOURCES_DIR / filename
        if not file_path.exists():
            print(f"[WARN] {filename} が見つかりません", file=sys.stderr)
            continue

        print(f"[INFO] 処理中: {filename} (encoding={encoding})")
        xml_text = file_path.read_text(encoding=encoding, errors="replace")

        n_units = 0
        for unit in iter_contents_units(xml_text, filename):
            n_units += 1
            text        = unit["text"]
            checkpoints = unit["checkpoints"]

            for pattern_type, matched, start, end in find_dates(text):
                br_n, pid = find_br_for_pos(end, checkpoints)
                rows.append({
                    "file":            filename,
                    "contents_id":     unit["contents_id"],
                    "紙_id":           pid,
                    "br_n":            br_n,
                    "pattern_type":    pattern_type,
                    "matched_date":    matched,
                    "context_excerpt": make_excerpt(text, start, end),
                })

        print(f"       CONTENTSユニット数: {n_units}")

    fieldnames = [
        "file", "contents_id", "紙_id", "br_n",
        "pattern_type", "matched_date", "context_excerpt",
    ]
    with open(OUTPUT_CSV, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    print(f"\n[DONE] {len(rows)} 件の日付候補を抽出 → {OUTPUT_CSV}")
    type_counts = Counter(r["pattern_type"] for r in rows)
    for pt, count in sorted(type_counts.items(), key=lambda x: x[1], reverse=True):
        print(f"  {pt}: {count} 件")


if __name__ == "__main__":
    main()
