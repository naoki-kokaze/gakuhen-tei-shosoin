#!/usr/bin/env python3
"""
run_llm.py
LLMによる日付正規化推論スクリプト。

gold_standard_sorted.csv の各行に対して Claude API を呼び出し、
4条件で日付を正規化する。

  A: 行のみ
  B: 紙コンテキストあり
  C: 紙コンテキスト＋アノテーションガイドライン
  D: 紙コンテキスト＋近傍紙横断コンテキスト＋アノテーションガイドライン（JSON出力）

Usage:
    python scripts/run_llm.py --condition A --dry-run
    python scripts/run_llm.py --condition B
    python scripts/run_llm.py --condition C --model claude-sonnet-4-6
    python scripts/run_llm.py --condition D --sample-ids 28,27,78,25,32,44,91,24,33,99
    python scripts/run_llm.py --condition D --dry-run

Output:
    outputs/llm_predictions_{condition}_{model_slug}.csv

環境変数:
    ANTHROPIC_API_KEY  Anthropic API キー（必須）

注意:
    system Python に anthropic が入っていない場合は venv を使う:
    /tmp/claude/llm_venv/bin/python3 scripts/run_llm.py --condition D --sample-ids 28,27,78
"""

import argparse
import csv
import json
import sys
from pathlib import Path

try:
    import anthropic
except ImportError:
    print("[ERROR] anthropic パッケージが見つかりません。")
    print("  インストール: pip install anthropic")
    print("  または venv 使用: /tmp/claude/llm_venv/bin/python3 scripts/run_llm.py ...")
    sys.exit(1)

BASE_DIR        = Path(__file__).parent.parent
CSV_PATH        = BASE_DIR / "outputs" / "gold_standard_sorted.csv"
GUIDELINE_PATH  = BASE_DIR / "docs" / "annotation_guidelines_date_normalization.md"

# 条件A・B 共通のベースプロンプト
SYSTEM_PROMPT_BASE = """\
あなたは正倉院文書の日付表記を正規化する専門家です。

【タスク】
検出された日付表現を、元号・年・月・日が揃った完全な和暦表記に正規化してください。

【ルール】
1. 完全形（元号＋年＋月＋日）はそのまま返す
2. 略称・省略形は、提供されたテキストを参考に元号・年・月を補完する
3. 「歳」字（例：天平勝宝七歳）は「年」と同等に扱い、そのまま使用する
4. テキストから判断できない場合は「要原史料確認」とだけ答える

【数字の表記】
- 必ず漢数字で出力する（「3」ではなく「三」、「8」ではなく「八」）
- 日付は原文の漢数字表記に従う（「廿八日」「十五日」「二日」など）
- アラビア数字は絶対に使わない

【出力形式】
正規化された日付のみを一行で出力する（説明・補足・括弧書きは一切不要）"""

# 条件C: ベースプロンプト＋アノテーションガイドライン
def build_system_prompt_C() -> str:
    guideline = GUIDELINE_PATH.read_text(encoding="utf-8")
    return (
        "あなたは正倉院文書の日付表記を正規化する専門家です。\n"
        "以下のアノテーションガイドラインに厳密に従って正規化してください。\n\n"
        + guideline
    )


# 条件D: アノテーションガイドライン＋近傍紙横断＋JSON出力
def build_system_prompt_D() -> str:
    guideline = GUIDELINE_PATH.read_text(encoding="utf-8")
    return (
        "あなたは正倉院文書の日付表記を正規化する専門家です。\n"
        "以下のアノテーションガイドラインに厳密に従って正規化してください。\n\n"
        + guideline
        + "\n\n"
        "【出力形式】\n"
        "必ず以下のJSON形式のみで出力してください（説明文・前置き・コードブロック記号は不要）。\n"
        '{"normalized_date": "...", "confidence": "high" | "low" | "uncertain", "evidence_paper_ids": ["紙ID1", ...]}\n'
        "- normalized_date: 正規化された完全な和暦表記\n"
        "- confidence: 確信度（high=確実 / low=推定 / uncertain=判断不能）\n"
        "- evidence_paper_ids: 判断の根拠となった近傍紙の紙IDリスト（同一紙の情報のみで解決できた場合は空配列）\n"
        "- 判断できない場合: normalized_date を「要原史料確認」とし、evidence_paper_ids を空配列にする\n"
        "- 推論や検討のメモを書いてもよいが、**必ず出力の最後の行にJSONオブジェクトのみを置くこと**"
    )


def build_user_message(row: dict, condition: str) -> str:
    matched = row["matched_date"]
    line   = row["line_text"]

    if condition == "A":
        return (
            f"検出された日付表現: {matched}\n"
            f"行テキスト: {line}"
        )
    elif condition == "D":
        context       = row.get("context", "").strip()
        cross_context = row.get("cross_context", "").strip()
        msg = (
            f"検出された日付表現: {matched}\n"
            f"行テキスト: {line}\n\n"
            f"【対象行の紙内テキスト（★が対象行）】\n{context}"
        )
        if cross_context:
            msg += f"\n\n【近傍の紙のテキスト（前後±3枚、紙IDつき）】\n{cross_context}"
        return msg
    else:
        context = row.get("context", "").strip()
        return (
            f"検出された日付表現: {matched}\n"
            f"行テキスト: {line}\n\n"
            f"【紙内の全テキスト（★が対象行）】\n{context}"
        )


def call_llm(client: anthropic.Anthropic, model: str, system_prompt: str, user_message: str,
             max_tokens: int = 80, prefill: "str | None" = None) -> str:
    messages: list[dict] = [{"role": "user", "content": user_message}]
    if prefill:
        messages.append({"role": "assistant", "content": prefill})
    response = client.messages.create(
        model=model,
        max_tokens=max_tokens,
        system=[
            {
                "type": "text",
                "text": system_prompt,
                "cache_control": {"type": "ephemeral"},
            }
        ],
        messages=messages,
    )
    text = response.content[0].text.strip()
    return (prefill + text) if prefill else text


def parse_D_output(text: str) -> dict:
    """条件DのJSON出力をパースする。推論テキストを含む場合は最後のJSONブロックを使う。"""
    import re

    def _extract(json_str: str):
        data = json.loads(json_str)
        return {
            "predicted_date":     data.get("normalized_date", "PARSE_ERROR"),
            "confidence":         data.get("confidence", ""),
            "evidence_paper_ids": "|".join(data.get("evidence_paper_ids", [])),
        }

    # まず全体をそのままパース
    try:
        return _extract(text)
    except (json.JSONDecodeError, KeyError):
        pass

    # 推論テキストが前にある場合：最後の {...} ブロックを優先
    blocks = list(re.finditer(r"\{[^{}]*\}", text, re.DOTALL))
    for block in reversed(blocks):
        try:
            return _extract(block.group())
        except (json.JSONDecodeError, KeyError):
            continue

    print(f"[PARSE_ERROR] 生テキスト:\n---\n{text}\n---")
    return {"predicted_date": "PARSE_ERROR", "confidence": "", "evidence_paper_ids": ""}


def model_to_slug(model: str) -> str:
    return model.replace("claude-", "").replace("-", "_").replace(".", "_")


SAMPLE_IDS_D = ["28", "27", "78", "25", "32", "44", "91", "24", "33", "99"]


def main() -> None:
    parser = argparse.ArgumentParser(description="LLM による日付正規化推論")
    parser.add_argument(
        "--condition", choices=["A", "B", "C", "D"], required=True,
        help="A: 行のみ  B: 紙コンテキストあり  C: 紙コンテキスト＋ガイドライン  D: 近傍紙横断＋ガイドライン（JSON出力）",
    )
    parser.add_argument(
        "--model", default="claude-haiku-4-5",
        help="使用モデル（デフォルト: claude-haiku-4-5）",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="最初の3件のみ処理してテスト出力する",
    )
    parser.add_argument(
        "--sample-ids", default=None,
        help="処理対象のIDをカンマ区切りで指定（例: 28,27,78）。指定なしは全件",
    )
    parser.add_argument(
        "--output", default=None,
        help="出力 CSV パス（省略時は自動命名）",
    )
    args = parser.parse_args()

    slug = model_to_slug(args.model)
    output_path = Path(args.output) if args.output else (
        BASE_DIR / "outputs" / f"llm_predictions_{args.condition}_{slug}.csv"
    )

    rows = list(csv.DictReader(open(CSV_PATH, encoding="utf-8-sig")))

    # ID フィルタ
    if args.sample_ids:
        target_ids = set(args.sample_ids.split(","))
        rows = [r for r in rows if r["id"] in target_ids]
        print(f"[INFO] --sample-ids フィルタ: {len(rows)} 件")
    if args.dry_run:
        rows = rows[:3]
        print(f"[DRY-RUN] 3件のみ処理します")

    # システムプロンプト選択
    if args.condition == "C":
        system_prompt = build_system_prompt_C()
        print(f"[INFO] アノテーションガイドライン読み込み: {GUIDELINE_PATH.name}")
    elif args.condition == "D":
        system_prompt = build_system_prompt_D()
        print(f"[INFO] 条件D: 近傍紙横断＋アノテーションガイドライン（JSON出力）")
        if not any("cross_context" in r for r in rows):
            print("[WARN] cross_context 列が見つかりません。先に add_context.py --cross を実行してください。")
    else:
        system_prompt = SYSTEM_PROMPT_BASE

    print(f"[INFO] 条件 {args.condition} / モデル {args.model} / {len(rows)} 件")
    print(f"[INFO] 出力先: {output_path}")

    client = anthropic.Anthropic()
    results = []

    for i, row in enumerate(rows, 1):
        user_msg  = build_user_message(row, args.condition)
        max_tok = 2000 if args.condition == "D" else 80
        try:
            raw = call_llm(client, args.model, system_prompt, user_msg,
                           max_tokens=max_tok)
        except Exception as e:
            print(f"[WARN] id={row['id']} API エラー: {e}")
            raw = "ERROR"

        if args.condition == "D":
            parsed = parse_D_output(raw)
            results.append({"id": row["id"], **parsed})
            correct    = row.get("correct_date") or row.get("matched_date", "")
            match_mark = "✓" if parsed["predicted_date"] == correct else "✗"
            print(
                f"  [{i:3d}/{len(rows)}] id={row['id']:>3s} {match_mark}"
                f"  予測: {parsed['predicted_date']}"
                f"  確信度: {parsed['confidence']}"
                f"  根拠紙: {parsed['evidence_paper_ids'] or '（同一紙）'}"
                f"  正解: {correct}"
            )
        else:
            results.append({"id": row["id"], "predicted_date": raw})
            correct    = row.get("correct_date") or row.get("matched_date", "")
            match_mark = "✓" if raw == correct else "✗"
            print(f"  [{i:3d}/{len(rows)}] id={row['id']:>3s} {match_mark}  予測: {raw}  正解: {correct}")

    if args.condition == "D":
        fieldnames = ["id", "predicted_date", "confidence", "evidence_paper_ids"]
    else:
        fieldnames = ["id", "predicted_date"]

    with open(output_path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(results)

    print(f"[DONE] → {output_path}")


if __name__ == "__main__":
    main()
