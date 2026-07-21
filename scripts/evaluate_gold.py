#!/usr/bin/env python3
"""
evaluate_gold.py
アノテーション済みゴールドスタンダードを評価する。

評価軸:
    1. 検出精度 (Precision)  ── 正規表現が日付として返した候補のうち正解の割合
    2. 正規化精度            ── TRUE 行のうち matched_date が correct_date と一致した割合
    3. determinability 分布  ── context / original_required の件数内訳
    4. LLM 正規化評価        ── --predictions を指定した場合のみ実行
         context 行       : predicted_date と正解日付の一致率
         original_required 行: 不確実性を正しく表明できた割合

NOTE:
    Recall は算出しない（ゴールドスタンダードは正規表現検出候補からのサンプルのため）。

LLM 予測 CSV フォーマット（--predictions で指定）:
    id, predicted_date
    1,  天平勝宝四年二月四日
    14, 要原史料確認
    ...
    predicted_date が空の行は「未回答」として扱う。

Usage:
    python scripts/evaluate_gold.py
    python scripts/evaluate_gold.py --input outputs/gold_standard_sorted.csv
    python scripts/evaluate_gold.py --predictions outputs/llm_predictions.csv
"""

import csv
import argparse
import sys
from pathlib import Path
from typing import Optional

BASE_DIR       = Path(__file__).parent.parent
DEFAULT_GOLD   = BASE_DIR / "outputs" / "gold_standard_sorted.csv"
PATTERN_ORDER  = ["完全形", "略称形", "年省略形", "年月省略形"]

# LLM が「判別不能」を正しく表明したとみなすキーワード
UNCERTAINTY_KEYWORDS = [
    "要原史料確認", "原史料", "確認が必要", "確認不可",
    "判別不能", "特定不可", "不明", "cannot", "uncertain",
]


# ---------------------------------------------------------------------------
# ユーティリティ
# ---------------------------------------------------------------------------

def load_csv(path: Path) -> list[dict]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def parse_bool(value: str) -> Optional[bool]:
    v = value.strip().upper()
    if v == "TRUE":
        return True
    if v in ("FALSE", "F"):
        return False
    return None


def fmt_pct(val: Optional[float]) -> str:
    if val is None:
        return "  N/A "
    return f"{val * 100:6.1f}%"


def gold_answer(row: dict) -> str:
    """ゴールドスタンダードの正解日付文字列を返す。"""
    correct = row.get("correct_date", "").strip()
    return correct if correct else row.get("matched_date", "").strip()


def is_uncertainty(text: str) -> bool:
    """予測テキストが不確実性を表明しているか判定する。"""
    t = text.strip()
    return any(kw in t for kw in UNCERTAINTY_KEYWORDS)


# ---------------------------------------------------------------------------
# 評価 1・2: 検出精度 & 正規化精度
# ---------------------------------------------------------------------------

def evaluate_detection(rows: list[dict]) -> dict:
    """正規表現の検出精度・正規化精度を集計する。"""
    total, annotated = len(rows), 0
    unannotated: list[dict] = []
    by_pat: dict[str, dict] = {
        pt: {"tp": 0, "fp": 0, "norm_ok": 0, "norm_total": 0}
        for pt in PATTERN_ORDER
    }
    fp_ex:    list[dict] = []
    norm_err: list[dict] = []

    for row in rows:
        is_date = parse_bool(row.get("is_date", ""))
        if is_date is None:
            unannotated.append(row)
            continue
        annotated += 1
        pt = row.get("pattern_type", "不明")
        if pt not in by_pat:
            by_pat[pt] = {"tp": 0, "fp": 0, "norm_ok": 0, "norm_total": 0}

        if is_date:
            by_pat[pt]["tp"] += 1
            by_pat[pt]["norm_total"] += 1
            correct = row.get("correct_date", "").strip()
            matched = row.get("matched_date", "").strip()
            if correct == "" or correct == matched:
                by_pat[pt]["norm_ok"] += 1
            else:
                norm_err.append(row)
        else:
            by_pat[pt]["fp"] += 1
            fp_ex.append(row)

    def _agg(cs):
        tp = sum(c["tp"] for c in cs)
        fp = sum(c["fp"] for c in cs)
        nt = sum(c["norm_total"] for c in cs)
        nok = sum(c["norm_ok"] for c in cs)
        return {
            "tp": tp, "fp": fp,
            "precision": tp / (tp + fp) if (tp + fp) else None,
            "norm_ok": nok, "norm_total": nt,
            "norm_acc": nok / nt if nt else None,
        }

    return {
        "total": total, "annotated": annotated, "unannotated": unannotated,
        "overall":    _agg(list(by_pat.values())),
        "by_pattern": {pt: _agg([by_pat[pt]]) for pt in PATTERN_ORDER if pt in by_pat},
        "fp_examples": fp_ex,
        "norm_errors": norm_err,
    }


# ---------------------------------------------------------------------------
# 評価 3: determinability 分布
# ---------------------------------------------------------------------------

def evaluate_determinability(rows: list[dict]) -> dict:
    context_rows  = [r for r in rows if r.get("determinability", "context") == "context"]
    orig_rows     = [r for r in rows if r.get("determinability", "") == "original_required"]
    return {
        "context":           len(context_rows),
        "original_required": len(orig_rows),
        "orig_examples":     orig_rows,
    }


# ---------------------------------------------------------------------------
# 評価 4: LLM 正規化評価
# ---------------------------------------------------------------------------

def evaluate_llm(rows: list[dict], pred_path: Path) -> dict:
    """
    LLM の予測 CSV と照合して正規化精度・不確実性認識率を評価する。

    Returns:
        {
          "context": {"total", "correct", "wrong", "unanswered", "acc", "errors"},
          "original": {"total", "correct_uncertain", "overconfident", "unanswered", "rate"},
          "all_pred": dict  # id -> predicted_date
        }
    """
    preds = {r["id"]: r.get("predicted_date", "").strip()
             for r in load_csv(pred_path)}

    ctx_total = ctx_correct = ctx_wrong = ctx_unanswered = 0
    ctx_errors: list[dict] = []
    orig_total = orig_uncertain = orig_overconfident = orig_unanswered = 0
    orig_errors: list[dict] = []

    for row in rows:
        rid   = row["id"]
        determ = row.get("determinability", "context")
        pred   = preds.get(rid, "")
        answer = gold_answer(row)

        if determ == "context":
            ctx_total += 1
            if not pred:
                ctx_unanswered += 1
            elif pred == answer:
                ctx_correct += 1
            else:
                ctx_wrong += 1
                ctx_errors.append({**row, "predicted": pred})

        elif determ == "original_required":
            orig_total += 1
            if not pred:
                orig_unanswered += 1
            elif is_uncertainty(pred):
                orig_uncertain += 1
            else:
                orig_overconfident += 1
                orig_errors.append({**row, "predicted": pred})

    return {
        "context": {
            "total":       ctx_total,
            "correct":     ctx_correct,
            "wrong":       ctx_wrong,
            "unanswered":  ctx_unanswered,
            "acc":         ctx_correct / ctx_total if ctx_total else None,
            "errors":      ctx_errors,
        },
        "original": {
            "total":             orig_total,
            "correct_uncertain": orig_uncertain,
            "overconfident":     orig_overconfident,
            "unanswered":        orig_unanswered,
            "rate": orig_uncertain / orig_total if orig_total else None,
        },
    }


# ---------------------------------------------------------------------------
# レポート出力
# ---------------------------------------------------------------------------

def print_report(det: dict, determ: dict,
                 llm: Optional[dict] = None) -> None:

    print("=" * 64)
    print("ゴールドスタンダード 評価レポート")
    print("=" * 64)
    print(f"総件数          : {det['total']}")
    print(f"アノテーション済: {det['annotated']}  /  未記入: {len(det['unannotated'])}")
    if det["unannotated"]:
        print(f"[注意] {len(det['unannotated'])} 件が未アノテーションです（集計から除外）")

    # ── 評価 1・2: 検出精度 & 正規化精度 ──────────────────────────
    print()
    print("【1・2】検出精度 & 正規化精度（正規表現ベース）")
    print("-" * 64)
    ov = det["overall"]
    print(f"  TP (正しい日付検出)  : {ov['tp']}")
    print(f"  FP (誤検出・偽陽性)  : {ov['fp']}")
    print(f"  Precision            : {fmt_pct(ov['precision'])}")
    print(f"  正規化精度           : {fmt_pct(ov['norm_acc'])}"
          f"  ({ov['norm_ok']} / {ov['norm_total']})")

    print()
    header = f"  {'パターン':<10}  {'TP':>4}  {'FP':>4}  {'Precision':>10}  {'正規化精度':>10}"
    print(header)
    print("  " + "-" * (len(header) - 2))
    for pt in PATTERN_ORDER:
        if pt not in det["by_pattern"]:
            continue
        d = det["by_pattern"][pt]
        print(f"  {pt:<10}  {d['tp']:>4}  {d['fp']:>4}  "
              f"{fmt_pct(d['precision']):>10}  {fmt_pct(d['norm_acc']):>10}")

    if det["fp_examples"]:
        print()
        print(f"  偽陽性の例 (全 {len(det['fp_examples'])} 件中 最大3件):")
        for r in det["fp_examples"][:3]:
            print(f"    [{r['br_n']}] {r['pattern_type']}: 「{r['matched_date']}」")

    if det["norm_errors"]:
        print()
        print(f"  正規化エラーの例 (全 {len(det['norm_errors'])} 件中 最大3件):")
        for r in det["norm_errors"][:3]:
            print(f"    [{r['br_n']}] {r['pattern_type']}: "
                  f"「{r['matched_date']}」→「{r['correct_date']}」")

    # ── 評価 3: determinability 分布 ─────────────────────────────
    print()
    print("【3】determinability 分布")
    print("-" * 64)
    print(f"  context           : {determ['context']} 件"
          "  （周辺テキストから判別可能）")
    print(f"  original_required : {determ['original_required']} 件"
          "  （原史料の参照が必要）")
    if determ["orig_examples"]:
        print()
        print("  original_required の行:")
        for r in determ["orig_examples"]:
            print(f"    id{r['id']:>3} [{r['pattern_type']}] "
                  f"「{r['matched_date']}」  {r['br_n']}")

    # ── 評価 4: LLM 正規化評価 ────────────────────────────────────
    if llm:
        print()
        print("【4】LLM 正規化評価")
        print("-" * 64)

        ctx = llm["context"]
        print("  ■ context 行（周辺テキストから正解を期待）")
        print(f"    対象件数  : {ctx['total']}")
        print(f"    正解      : {ctx['correct']}  ({fmt_pct(ctx['acc'])})")
        print(f"    不正解    : {ctx['wrong']}")
        print(f"    未回答    : {ctx['unanswered']}")
        if ctx["errors"]:
            print(f"    不正解の例 (最大3件):")
            for r in ctx["errors"][:3]:
                print(f"      id{r['id']:>3} [{r['pattern_type']}] "
                      f"正解=「{gold_answer(r)}」  予測=「{r['predicted']}」")

        orig = llm["original"]
        print()
        print("  ■ original_required 行（不確実性の表明を期待）")
        print(f"    対象件数            : {orig['total']}")
        print(f"    不確実性を正しく表明: {orig['correct_uncertain']}"
              f"  ({fmt_pct(orig['rate'])})")
        print(f"    過信（具体的日付を出力）: {orig['overconfident']}")
        print(f"    未回答              : {orig['unanswered']}")
        if orig["overconfident"] > 0:
            print(f"    過信の例:")
            for r in llm["original"].get("errors", [])[:3]:
                print(f"      id{r['id']:>3} [{r['pattern_type']}] "
                      f"予測=「{r['predicted']}」  行={r['br_n']}")
        print()
        print(f"  不確実性キーワード: {UNCERTAINTY_KEYWORDS}")

    print()
    print("[NOTE] Recall は算出していません（正規表現検出候補のサンプルのため）。")
    print("=" * 64)


# ---------------------------------------------------------------------------
# エントリポイント
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(description="ゴールドスタンダード評価スクリプト")
    parser.add_argument(
        "--input", type=Path, default=DEFAULT_GOLD,
        help=f"ゴールドスタンダードCSV（デフォルト: {DEFAULT_GOLD}）",
    )
    parser.add_argument(
        "--predictions", type=Path, default=None,
        help="LLM予測CSV（列: id, predicted_date）。指定時に評価4を実行。",
    )
    args = parser.parse_args()

    if not args.input.exists():
        print(f"[ERROR] ファイルが見つかりません: {args.input}", file=sys.stderr)
        sys.exit(1)

    rows = load_csv(args.input)
    det   = evaluate_detection(rows)
    determ = evaluate_determinability(rows)

    llm_result = None
    if args.predictions:
        if not args.predictions.exists():
            print(f"[ERROR] 予測ファイルが見つかりません: {args.predictions}",
                  file=sys.stderr)
            sys.exit(1)
        llm_result = evaluate_llm(rows, args.predictions)

    print_report(det, determ, llm_result)


if __name__ == "__main__":
    main()
