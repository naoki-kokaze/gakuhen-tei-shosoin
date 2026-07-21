#!/usr/bin/env python3
"""
run_contents_experiment.py — 全パターン・CONTENTSベース実験版（2026-05-26 改訂）

ゴールドスタンダード100件（完全形・略称形・年省略形・年月省略形）を対象に、
CONTENTSユニットを参照単位として日付復元実験を行う。

コンテキスト方針:
  CONTENTS帰属あり : 同一CONTENTSユニット全紙をコンテキストとして使用。
                     ANCHOR_MAPに登録されたCONTENTSには外部アンカー紙を自動注入。
  CONTENTS帰属なし : 構造的年月空間（resolution_spaces_detail.csv）をフォールバック。

距離分析（ΔC）:
  LLMが出力する evidence_paper_ids をもとに、参照先CONTENTSとの距離を算出。
    ΔC = 0 : 同一CONTENTSユニット内で完結（外部参照なし）
    ΔC ≥ 1 : 外部CONTENTSを参照（値はCONTENTS IDの差の最大値）

original_required（confirmed=FALSE の3件）は精度評価対象外だが、
requires_expert_review が true になるかを確認するために処理する。

Usage:
    python3 scripts/run_contents_experiment.py
    python3 scripts/run_contents_experiment.py --dry-run
    python3 scripts/run_contents_experiment.py --ids 14,44,97
    python3 scripts/run_contents_experiment.py --anchor-kids 608090011

Options:
    --dry-run      APIを呼ばず最初の3件のコンテキストのみ確認
    --ids          対象IDをカンマ区切りで指定（デバッグ用）
    --anchor-kids  ANCHOR_MAPに加えて追加注入するアンカー紙kidをカンマ区切りで指定

Output:
    outputs/llm_predictions_contents_full_sonnet_4_6.csv
    outputs/results_contents_full.md
"""

import argparse
import csv
import json
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Tuple

try:
    import anthropic
except ImportError:
    print("[ERROR] anthropic パッケージが見つかりません。")
    sys.exit(1)

BASE_DIR    = Path(__file__).parent.parent
SRC_DIR     = BASE_DIR / "sources" / "dai_xml_final2"
GOLD_PATH   = BASE_DIR / "outputs" / "gold_standard_contents.csv"
SPACES_PATH = BASE_DIR / "outputs" / "resolution_spaces_detail.csv"
GUIDE_PATH  = BASE_DIR / "docs" / "annotation_guidelines_date_normalization.md"
OUT_CSV     = BASE_DIR / "outputs" / "llm_predictions_contents_full_sonnet_4_6.csv"
OUT_MD      = BASE_DIR / "outputs" / "results_contents_full.md"

MODEL = "claude-sonnet-4-6"

FILE_ENCODINGS = {
    "dai12.xml": "utf-8",
    "dai13.xml": "utf-8-sig",
}

# 既知の外部アンカーマップ: contents_id (int) → [anchor_kid_bare, ...]
# 専門家確認済み: CONTENTS #230 は帳簿で年月情報が自己完結せず、
# CONTENTS #229 末尾紙 kid:608100011（PG386、「天平宝字二年七月七日」含む）が錨紙。
# CONTENTS #256（充千手経紙帳）は「二年」のみで元号なし。直前 CONTENTS #235 先頭紙
# kid:608060051（「天平宝字二年七月九日」含む）をアンカーとして注入する。
ANCHOR_MAP: Dict[int, List[str]] = {
    230: ["608100011"],
    256: ["608060051"],
}

PATTERN_ORDER = ["完全形", "略称形", "年省略形", "年月省略形"]


# ---------------------------------------------------------------------------
# XML パース
# ---------------------------------------------------------------------------

def parse_xml(filepath: Path, encoding: str = "utf-8"):
    """
    Returns:
        paper_texts : {bare_pid: str}
        paper_order : [bare_pid, ...]
        contents_units: [{contents_id, n_papers, papers:[bare_pid]}]
    """
    text = filepath.read_text(encoding=encoding, errors="replace")

    paper_texts: Dict[str, str] = {}
    paper_order: List[str] = []
    current_pid: Optional[str] = None
    current_lines: List[str] = []

    for m in re.finditer(
        r'(<紙(?:\s+kid="([^"]*)"|\s+did="([^"]*)"|\s+)[^>]*>)'
        r'|(</紙>)'
        r'|(<BR\s+n="[^"]*"\s*/>)'
        r'|([^<]+)',
        text, re.DOTALL
    ):
        if m.group(1):
            kid = m.group(2)
            did = m.group(3)
            current_pid = kid if kid else (f"did:{did}" if did is not None else "did:unknown")
            current_lines = []
            paper_order.append(current_pid)
        elif m.group(4):
            if current_pid:
                paper_texts[current_pid] = "\n".join(current_lines).strip()
            current_pid = None
            current_lines = []
        elif m.group(6) and current_pid:
            s = m.group(6).strip()
            if s and not s.startswith("!--") and "-->" not in s:
                current_lines.append(s)

    # CONTENTS ユニット（全スパン）
    paper_positions: List[Tuple[int, str]] = []
    for m in re.finditer(r'<紙(?:\s+kid="([^"]*)"|\s+did="([^"]*)")', text):
        pid = m.group(1) if m.group(1) else f'did:{m.group(2)}'
        paper_positions.append((m.start(), pid))

    def header_paper_at(pos: int) -> Optional[str]:
        cur = None
        for ppos, pid in paper_positions:
            if ppos <= pos:
                cur = pid
            else:
                break
        return cur

    opens  = [(m.start(), int(m.group(1)))
               for m in re.finditer(r'<!--<CONTENTS ID="(\d+)">-->', text)]
    closes = [m.start() for m in re.finditer(r'<!--</CONTENTS>-->', text)]

    contents_units = []
    ci = 0
    for open_pos, cid in opens:
        while ci < len(closes) and closes[ci] < open_pos:
            ci += 1
        if ci >= len(closes):
            break
        close_pos = closes[ci]
        header  = header_paper_at(open_pos)
        segment = text[open_pos:close_pos]
        inner   = re.findall(r'<紙 kid="([^"]+)"', segment)
        all_pids: List[str] = []
        if header:
            all_pids.append(header)
        all_pids += [p for p in inner if p != header]
        contents_units.append({
            "contents_id": cid,
            "n_papers": len(all_pids),
            "papers": all_pids,
        })
        ci += 1

    return paper_texts, paper_order, contents_units


def build_paper_index():
    """両ファイルをパースして統合インデックスを返す。

    Returns:
        paper_texts : {bare_pid: str}
        paper_order : [bare_pid, ...]
        all_units   : [{...}]  複数紙CONTENTSのみ
        pid2unit    : {bare_pid: unit}  複数紙CONTENTSのみ
        pid2cid     : {bare_pid: contents_id}  全CONTENTSユニット対象（ΔC計算用）
    """
    paper_texts: Dict[str, str] = {}
    paper_order: List[str] = []
    all_units: List[dict] = []
    pid2unit: Dict[str, dict] = {}
    pid2cid:  Dict[str, int]  = {}

    for fname, enc in FILE_ENCODINGS.items():
        texts, order, units = parse_xml(SRC_DIR / fname, encoding=enc)
        paper_texts.update(texts)
        paper_order.extend(order)
        for u in units:
            for pid in u["papers"]:
                pid2cid[pid] = u["contents_id"]
            if u["n_papers"] >= 2:
                all_units.append(u)
                for pid in u["papers"]:
                    pid2unit[pid] = u

    return paper_texts, paper_order, all_units, pid2unit, pid2cid


# ---------------------------------------------------------------------------
# コンテキスト構築
# ---------------------------------------------------------------------------

def build_contents_context(target_pid: str, unit: dict, paper_texts: dict,
                            matched_date: str, anchor_kids: List[str]) -> str:
    """CONTENTSユニット全紙テキストを結合。外部アンカー紙を先頭に付加。"""
    lines: List[str] = []

    if anchor_kids:
        lines.append(
            "【直前CONTENTSの錨紙（外部アンカー）】\n"
            "※ 以下の紙は対象CONTENTSの直前に位置し、日付の手がかりとなります。\n"
        )
        for ak in anchor_kids:
            txt = paper_texts.get(ak, "(テキストなし)")
            lines.append(f"--- 錨紙 kid:{ak} ---")
            lines.append(txt)
        lines.append("")

    lines.append(f"【CONTENTS #{unit['contents_id']} 全{unit['n_papers']}枚の内容】\n")
    for pid in unit["papers"]:
        txt    = paper_texts.get(pid, "(テキストなし)")
        marker = " ←【対象紙】" if pid == target_pid else ""
        lines.append(f"--- 紙ID: {pid}{marker} ---")
        if pid == target_pid and matched_date:
            txt = txt.replace(matched_date, f"★ {matched_date}")
        lines.append(txt)

    return "\n".join(lines)


def build_space_context(target_pid: str, space_rows: list, paper_texts: dict,
                        matched_date: str) -> str:
    """構造的年月空間の全紙テキストを結合（フォールバック用）"""
    anchor_date = space_rows[0]["anchor_date"] if space_rows else "不明"
    lines = [f"【構造的解決空間（{anchor_date}）全{len(space_rows)}枚の内容】\n"]
    for row in space_rows:
        pid     = row["pid"]
        pid_bare = pid.replace("kid:", "")
        txt     = paper_texts.get(pid_bare, "(テキストなし)")
        marker  = " ←【対象紙】" if pid == target_pid else ""
        anchor  = " ←【錨紙】"  if row["is_anchor"] == "1" else ""
        lines.append(f"--- 紙ID: {pid}{anchor}{marker} ---")
        if pid == target_pid and matched_date:
            txt = txt.replace(matched_date, f"★ {matched_date}")
        lines.append(txt)
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 距離分析
# ---------------------------------------------------------------------------

def compute_delta_c(target_cid: Optional[int],
                    evidence_pids_str: str,
                    pid2cid: Dict[str, int]) -> Tuple[int, list]:
    """
    target_cid        : 対象CONTENTSのID
    evidence_pids_str : LLM出力の evidence_paper_ids を "|" 区切りで結合した文字列
    pid2cid           : {bare_pid: contents_id}

    Returns:
        (max_delta_c, details)
        max_delta_c : 参照先CONTENTSとの最大距離（外部参照なし or 不明 → 0）
        details     : [(pid, evidence_cid_or_None, delta_c_or_None), ...]
    """
    if not target_cid or not evidence_pids_str:
        return 0, []

    pids = [p.strip() for p in evidence_pids_str.split("|") if p.strip()]
    if not pids:
        return 0, []

    details = []
    for pid in pids:
        bare = pid.replace("kid:", "").replace("did:", "")
        ecid = pid2cid.get(bare)
        delta = abs(target_cid - ecid) if ecid is not None else None
        details.append((pid, ecid, delta))

    valid = [d[2] for d in details if d[2] is not None]
    return (max(valid) if valid else 0), details


# ---------------------------------------------------------------------------
# LLM
# ---------------------------------------------------------------------------

def build_system_prompt() -> str:
    guide = GUIDE_PATH.read_text(encoding="utf-8")
    return (
        "あなたは正倉院文書の日付表記を正規化する専門家です。\n"
        "以下のアノテーションガイドラインに厳密に従って正規化してください。\n\n"
        + guide
        + "\n\n"
        "【出力形式】\n"
        "必ず以下のJSON形式のみで出力してください（説明文・前置き・コードブロック記号は不要）。\n"
        '{"normalized_date": "...", "confidence": "high" | "low" | "uncertain", '
        '"requires_expert_review": true | false, '
        '"evidence_paper_ids": ["kid:XXXX", ...]}\n'
        "- normalized_date: 正規化された完全な和暦表記（漢数字のみ）\n"
        "- confidence: 確信度（high=確実 / low=推定 / uncertain=判断不能）\n"
        "- requires_expert_review: 専門家による原史料確認が必要な場合は true\n"
        "  年月省略形（年・月ともに省略された日付）および推定・外部参照に基づく場合は true\n"
        "- evidence_paper_ids: 判断の根拠となった紙のIDリスト（「kid:XXXX」形式）\n"
        "- 判断できない場合: normalized_date を「要原史料確認」とし confidence を \"uncertain\" に\n"
        "- 推論メモを書いてもよいが、**最後の行にJSONオブジェクトのみを置くこと**"
    )


def build_user_message(matched: str, context_str: str) -> str:
    return f"検出された日付表現: {matched}\n\n{context_str}"


def call_llm_with_retry(client, system_prompt: str, user_msg: str,
                         max_retries: int = 4) -> str:
    for attempt in range(1, max_retries + 1):
        try:
            resp = client.messages.create(
                model=MODEL,
                max_tokens=2000,
                system=[{"type": "text", "text": system_prompt,
                          "cache_control": {"type": "ephemeral"}}],
                messages=[{"role": "user", "content": user_msg}],
            )
            return resp.content[0].text.strip()
        except Exception as e:
            if "rate_limit" in str(e).lower() or "529" in str(e) or "429" in str(e):
                wait = 65 * attempt
                print(f"    [RATE LIMIT] attempt {attempt}/{max_retries}, {wait}s 待機…")
                time.sleep(wait)
            else:
                raise
    return "ERROR"


def parse_json_output(raw: str) -> dict:
    def _try(s: str) -> dict:
        d = json.loads(s)
        return {
            "predicted_date":         d.get("normalized_date", "PARSE_ERROR"),
            "confidence":             d.get("confidence", ""),
            "requires_expert_review": d.get("requires_expert_review", True),
            "evidence_paper_ids":     "|".join(d.get("evidence_paper_ids", [])),
        }
    try:
        return _try(raw)
    except Exception:
        pass
    for block in reversed(list(re.finditer(r"\{[^{}]*\}", raw, re.DOTALL))):
        try:
            return _try(block.group())
        except Exception:
            continue
    return {"predicted_date": "PARSE_ERROR", "confidence": "",
            "requires_expert_review": True, "evidence_paper_ids": ""}


# ---------------------------------------------------------------------------
# Markdown 出力
# ---------------------------------------------------------------------------

def write_markdown(results: List[dict]) -> None:
    eval_res = [r for r in results if not r["is_orig_req"]]
    orig_res = [r for r in results if r["is_orig_req"]]

    n_total   = len(eval_res)
    n_correct = sum(1 for r in eval_res if r["is_correct"])
    acc_all   = n_correct / n_total * 100 if n_total else 0

    md: List[str] = []
    md.append("# CONTENTSベース日付復元実験 全パターン結果\n")
    md.append(f"- モデル: {MODEL}")
    md.append(f"- 評価対象: {n_total} 件（original_required {len(orig_res)} 件は別記）")
    md.append(f"- 正解数: {n_correct} / {n_total}（{acc_all:.1f}%）\n")

    # パターン別正解率
    md.append("## パターン別正解率\n")
    md.append("| パターン | 件数 | 正解 | 正解率 |")
    md.append("|---|---|---|---|")
    for pt in PATTERN_ORDER:
        pt_rows = [r for r in eval_res if r["pattern_type"] == pt]
        n = len(pt_rows)
        c = sum(1 for r in pt_rows if r["is_correct"])
        md.append(f"| {pt} | {n} | {c} | {f'{c/n*100:.1f}%' if n else '—'} |")
    md.append(f"| **合計** | **{n_total}** | **{n_correct}** | **{acc_all:.1f}%** |\n")

    # 距離分析
    md.append("## 距離分析（ΔC: CONTENTSユニット間距離）\n")
    md.append(
        "ΔC = 0：同一CONTENTSユニット内で完結  \n"
        "ΔC ≥ 1：外部CONTENTSを参照（値はCONTENTS ID差の最大値）\n"
    )
    dc_counter = Counter(r["delta_c"] for r in eval_res)
    md.append("| ΔC | 件数 | 割合 |")
    md.append("|---|---|---|")
    for dc in sorted(dc_counter):
        n = dc_counter[dc]
        md.append(f"| {dc} | {n} | {n/n_total*100:.1f}% |")

    md.append("\n### パターン別 ΔC（正解件のみ）\n")
    md.append("| パターン | 正解件数 | 平均ΔC | 最大ΔC |")
    md.append("|---|---|---|---|")
    for pt in PATTERN_ORDER:
        correct = [r for r in eval_res if r["pattern_type"] == pt and r["is_correct"]]
        n = len(correct)
        if n:
            avg = sum(r["delta_c"] for r in correct) / n
            mx  = max(r["delta_c"] for r in correct)
            md.append(f"| {pt} | {n} | {avg:.1f} | {mx} |")
        else:
            md.append(f"| {pt} | 0 | — | — |")

    # 個別結果
    md.append("\n## 個別結果\n")
    md.append("| ID | パターン | 対象 | 予測 | 正解 | 判定 | 確信度 | ΔC | スコープ |")
    md.append("|---|---|---|---|---|---|---|---|---|")
    for r in eval_res:
        mark = "✓" if r["is_correct"] else "✗"
        md.append(
            f"| #{r['id']} | {r['pattern_type']} | {r['matched']} "
            f"| {r['predicted']} | {r['correct']} | {mark} "
            f"| {r['confidence']} | {r['delta_c']} | {r['scope']} |"
        )

    # original_required
    if orig_res:
        md.append("\n## original_required（正解未確定・専門家確認待ち）\n")
        md.append("| ID | 紙ID | 対象 | 予測 | requires_expert_review | 確信度 |")
        md.append("|---|---|---|---|---|---|")
        for r in orig_res:
            md.append(
                f"| #{r['id']} | {r['pid']} | {r['matched']} "
                f"| {r['predicted']} | {r['requires_expert_review']} | {r['confidence']} |"
            )

    OUT_MD.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"[DONE] → {OUT_MD}")


# ---------------------------------------------------------------------------
# メイン
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true",
                        help="APIを呼ばず最初の3件のコンテキストのみ確認")
    parser.add_argument("--ids", default=None,
                        help="対象IDをカンマ区切りで指定（デバッグ用）")
    parser.add_argument("--anchor-kids", default=None,
                        help="ANCHOR_MAPに加えて追加注入するアンカー紙kidをカンマ区切りで指定")
    args = parser.parse_args()

    extra_anchors = [k.strip() for k in args.anchor_kids.split(",")] if args.anchor_kids else []

    # ゴールド読み込み
    all_rows = list(csv.DictReader(open(GOLD_PATH, encoding="utf-8-sig")))
    eval_rows = [r for r in all_rows if r["confirmed"] == "TRUE"]
    orig_rows = [r for r in all_rows if r["confirmed"] == "FALSE"]

    if args.ids:
        target_ids = set(args.ids.split(","))
        eval_rows = [r for r in eval_rows if r["id"] in target_ids]
        orig_rows = [r for r in orig_rows if r["id"] in target_ids]
    if args.dry_run:
        eval_rows = eval_rows[:3]
        orig_rows = []

    process_rows = eval_rows + orig_rows
    print(f"[INFO] 評価対象: {len(eval_rows)} 件 / original_required: {len(orig_rows)} 件")
    pt_counts = Counter(r["pattern_type"] for r in eval_rows)
    for pt in PATTERN_ORDER:
        print(f"       {pt}: {pt_counts.get(pt, 0)} 件")

    # XML パース
    print("[INFO] XMLパース中…")
    paper_texts, paper_order, all_units, pid2unit, pid2cid = build_paper_index()
    print(f"[INFO] 紙数: {len(paper_texts)}, 複数紙CONTENTSユニット: {len(all_units)}")

    # 構造的年月空間（フォールバック用）
    spaces: Dict[str, list] = defaultdict(list)
    with open(SPACES_PATH, encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            spaces[row["space_id"]].append(row)
    pid2space: Dict[str, list] = {}
    for sid, rows in spaces.items():
        for row in rows:
            pid2space.setdefault(row["pid"], []).append(rows)

    system_prompt = build_system_prompt()
    client = None if args.dry_run else anthropic.Anthropic()

    results: List[dict] = []

    for i, g in enumerate(process_rows, 1):
        gid       = g["id"]
        raw_pid   = g["紙_id"]
        pid_bare  = raw_pid.replace("kid:", "")
        br_n      = g["br_n"]
        matched   = g["matched_date"]
        correct   = g["correct_date"]
        pattern   = g["pattern_type"]
        is_orig   = (g["confirmed"] == "FALSE")
        cid_str   = g.get("contents_id", "")
        target_cid = int(cid_str) if cid_str else None

        # 自動アンカー（ANCHOR_MAPから）+ 手動追加分
        anchor_kids = list(ANCHOR_MAP.get(target_cid, [])) + extra_anchors

        # コンテキスト選択
        unit = pid2unit.get(pid_bare)
        if unit:
            anchor_label = f" +アンカー{anchor_kids}" if anchor_kids else ""
            scope = f"CONTENTS #{unit['contents_id']} ({unit['n_papers']}枚{anchor_label})"
            ctx   = build_contents_context(pid_bare, unit, paper_texts,
                                           matched, anchor_kids)
        else:
            space_rows_list = pid2space.get(raw_pid)
            if space_rows_list:
                space_rows = space_rows_list[0]
                scope = (f"構造的年月空間 "
                         f"(space_id={space_rows[0]['space_id']}, {len(space_rows)}枚)")
                ctx   = build_space_context(raw_pid, space_rows, paper_texts, matched)
            else:
                scope = "コンテキストなし"
                ctx   = (f"【対象紙 {raw_pid} のテキスト】\n"
                         + paper_texts.get(pid_bare, "(なし)"))

        orig_mark = " [original_required]" if is_orig else ""
        print(f"  [{i:3d}/{len(process_rows)}] id={gid} {pattern} 「{matched}」"
              f"{orig_mark} ({scope})")

        if args.dry_run:
            print(f"    [DRY-RUN] context先頭200字: {ctx[:200].replace(chr(10),' ')}")
            continue

        user_msg = build_user_message(matched, ctx)
        raw      = call_llm_with_retry(client, system_prompt, user_msg)
        parsed   = parse_json_output(raw)
        time.sleep(3)

        pred   = parsed["predicted_date"]
        conf   = parsed["confidence"]
        rer    = parsed["requires_expert_review"]
        ev_str = parsed["evidence_paper_ids"]

        is_ok = None if is_orig else (pred == correct)
        mark  = "✓" if is_ok else ("—" if is_ok is None else "✗")
        print(f"    {mark} 予測: {pred}  正解: {correct or '(未確定)'}  "
              f"確信度: {conf}  rer: {rer}")

        delta_c, delta_details = compute_delta_c(target_cid, ev_str, pid2cid)

        results.append({
            "id":                     gid,
            "pid":                    raw_pid,
            "pattern_type":           pattern,
            "matched":                matched,
            "correct":                correct,
            "predicted":              pred,
            "is_correct":             is_ok,
            "is_orig_req":            is_orig,
            "scope":                  scope,
            "confidence":             conf,
            "requires_expert_review": rer,
            "evidence_paper_ids":     ev_str,
            "delta_c":                delta_c,
        })

    if args.dry_run:
        print("[DRY-RUN] 終了")
        return

    # CSV 出力
    fieldnames = [
        "id", "pattern_type", "matched", "correct", "predicted",
        "is_correct", "confidence", "requires_expert_review",
        "evidence_paper_ids", "delta_c", "scope",
    ]
    with open(OUT_CSV, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for r in results:
            w.writerow({k: r[k] for k in fieldnames})
    print(f"[DONE] → {OUT_CSV}")

    write_markdown(results)


if __name__ == "__main__":
    main()
