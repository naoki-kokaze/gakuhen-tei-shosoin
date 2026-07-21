#!/usr/bin/env python3
"""
probe_boundary.py
Stage 2: 構造的解決空間内の中間紙から省略形日付を検出し、
         LLM による日付解決の距離限界を実証する。

アプローチ:
  - 錨紙から対象紙への一方向コンテキストのみ与える（未来情報なし）
  - 距離ごとの正解率を計測して「実用的終端距離」を推定する

Usage:
    # 候補確認のみ（API不使用）
    python scripts/probe_boundary.py --space 122 --detect-only

    # LLM プロービング実行
    python scripts/probe_boundary.py --space 122
    python scripts/probe_boundary.py --space 122,123

Output:
    outputs/probe_candidates_{space_id}.csv  -- 検出した省略形日付
    outputs/probe_results_{space_id}.csv     -- LLM解決結果
    outputs/probe_summary_{space_id}.md      -- 距離別正解率レポート
"""

import argparse
import csv
import json
import re
import sys
from pathlib import Path

BASE_DIR        = Path(__file__).parent.parent
SOURCES_DIR     = BASE_DIR / "sources" / "dai_xml_final2"
GUIDELINE_PATH  = BASE_DIR / "docs" / "annotation_guidelines_date_normalization.md"
DETAIL_CSV      = BASE_DIR / "outputs" / "resolution_spaces_detail.csv"
ANCHOR_CSV      = BASE_DIR / "outputs" / "anchor_papers.csv"
OUT_DIR         = BASE_DIR / "outputs"

# ------------------------------------------------------------------ 日付検出
# extract_dates.py と同一のパターン定義

_ERA = (
    r"(?:天平感宝|天平勝宝|天平宝字|天平神護|神護景雲|"
    r"大宝|慶雲|和銅|霊亀|養老|神亀|天平|天応|"
    r"宝亀|延暦|弘仁|天長|承和|"
    r"神護|勝宝|宝字|感宝|景雲)"
)
_YEAR  = r"[一二三四五六七八九十百千元]{1,4}年"
_MONTH = r"(?:閏)?[一二三四五六七八九十正]{1,3}月"
_DAY   = r"[一二三四五六七八九十廿卅朔晦]{1,3}日"
_QUANTITY_SUFFIX = re.compile(r"[分程以内外来]")

PATTERNS = [
    ("完全形",   re.compile(rf"{_ERA}{_YEAR}{_MONTH}{_DAY}")),
    ("略称形",   re.compile(rf"{_YEAR}{_MONTH}{_DAY}")),
    ("年省略形", re.compile(rf"{_MONTH}{_DAY}")),
    ("年月省略形", re.compile(rf"{_DAY}")),
]

_TOKEN = re.compile(
    r"(<紙[^>]*>)"
    r"|(<BR\s+n=[\"']([^\"']*)[\"']\s*/>)"
    r"|(<[^>]+>)"
    r"|([^<]+)",
    flags=re.DOTALL,
)


def _紙_id(tag):
    for attr in ("kid", "did"):
        m = re.search(rf'{attr}=["\']([^"\']*)["\']', tag)
        if m:
            return f"{attr}:{m.group(1)}"
    return ""


def find_dates(line_text):
    results = []
    for pattern_type, pat in PATTERNS:
        for m in pat.finditer(line_text):
            start, end = m.start(), m.end()
            after = line_text[end:end + 1]
            if _QUANTITY_SUFFIX.match(after):
                continue
            dominated = any(rs <= start and end <= re_ for _, _, rs, re_ in results)
            if not dominated:
                results.append((pattern_type, m.group(), start, end))
    return results


def iter_lines(xml_text):
    xml_text = re.sub(r"<!--.*?-->", "", xml_text, flags=re.DOTALL)
    current_pid = ""
    buffer = []
    for m in _TOKEN.finditer(xml_text):
        紙_tag, _, br_n, _, text = m.group(1), m.group(2), m.group(3), m.group(4), m.group(5)
        if 紙_tag:
            current_pid = _紙_id(紙_tag)
            buffer = []
        elif br_n is not None:
            line_text = "".join(buffer).strip()
            buffer = []
            if line_text:
                yield {"pid": current_pid, "br_n": br_n, "line_text": line_text}
        elif text:
            buffer.append(text)


# ------------------------------------------------------------------ 紙テキスト構築

def build_paper_texts():
    """pid → {text, lines: [(br_n, line_text), ...]} を返す。"""
    papers = {}
    for fname, enc in [("dai12.xml", "utf-8"), ("dai13.xml", "utf-8-sig")]:
        xml = (SOURCES_DIR / fname).read_text(encoding=enc, errors="replace")
        for line in iter_lines(xml):
            pid = line["pid"]
            if pid not in papers:
                papers[pid] = {"lines": []}
            papers[pid]["lines"].append((line["br_n"], line["line_text"]))
    for pid, d in papers.items():
        d["text"] = "\n".join(t for _, t in d["lines"])
    return papers


# ------------------------------------------------------------------ 空間読み込み

def load_space(space_id):
    """指定 space_id の紙リスト（rel_pos 順）を返す。"""
    space_id = str(space_id)
    papers = []
    with open(DETAIL_CSV, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row["space_id"] == space_id:
                papers.append(row)
    papers.sort(key=lambda r: int(r["rel_pos"]))
    return papers


def load_anchor_info(space_id):
    space_id = str(space_id)
    with open(ANCHOR_CSV, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row["space_id"] == space_id:
                return row
    return None


# ------------------------------------------------------------------ 候補検出

PROBE_PATTERNS = {"年省略形", "年月省略形"}  # 完全形・略称形は錨なので除外


def detect_candidates(space_papers, paper_texts, anchor_pid):
    """中間紙と対象紙から省略形日付候補を検出する（1紙1件・最初の候補のみ）。
    has_own_date: その紙が別の完全形・略称形日付を内部に持つかどうか（self-anchored の指標）
    """
    # has_own_date情報を detail CSV から取得
    own_date_pids = {p["pid"] for p in space_papers if p.get("has_own_date") == "1"}

    candidates = []
    for paper in space_papers:
        pid = paper["pid"]
        if pid == anchor_pid:
            continue  # 錨紙自体は除外
        if pid not in paper_texts:
            continue
        pd = paper_texts[pid]
        has_own = pid in own_date_pids
        for br_n, line_text in pd["lines"]:
            dates = find_dates(line_text)
            for pat_type, matched, _, _ in dates:
                if pat_type in PROBE_PATTERNS:
                    # ★マーカーを付けた対象行コンテキスト
                    starred_lines = []
                    for bn, lt in pd["lines"]:
                        marker = "★ " if bn == br_n else "　 "
                        starred_lines.append(marker + lt)
                    candidates.append({
                        "rel_pos":     int(paper["rel_pos"]),
                        "pid":         pid,
                        "br_n":        br_n,
                        "pattern":     pat_type,
                        "matched":     matched,
                        "line_text":   line_text,
                        "paper_ctx":   "\n".join(starred_lines),
                        "has_own_date": has_own,  # True = 自己日付保有紙
                    })
                    break  # 1紙1候補
            else:
                continue
            break
    return candidates


# ------------------------------------------------------------------ コンテキスト構築

def build_cross_context(space_papers, anchor_idx, candidate_rel_pos, paper_texts):
    """錨紙から候補紙の直前まで（一方向）のクロスコンテキストを構築する。"""
    parts = []
    for paper in space_papers:
        rp = int(paper["rel_pos"])
        if rp > candidate_rel_pos:
            break
        pid = paper["pid"]
        text = paper_texts.get(pid, {}).get("text", "")
        if text:
            parts.append(f"【{pid}】\n{text}")
    return "\n\n".join(parts)


# ------------------------------------------------------------------ LLM プロービング

def build_system_prompt():
    guideline = GUIDELINE_PATH.read_text(encoding="utf-8")
    return (
        "あなたは正倉院文書の日付表記を正規化する専門家です。\n"
        "以下のアノテーションガイドラインに厳密に従って正規化してください。\n\n"
        + guideline
        + "\n\n"
        "【出力形式】\n"
        "必ず以下のJSON形式のみで出力してください。\n"
        '{"normalized_date": "...", "confidence": "high" | "low" | "uncertain"}\n'
        "- normalized_date: 完全な和暦表記（元号＋年＋月＋日）\n"
        "- confidence: high / low / uncertain\n"
        "- 判断できない場合は normalized_date を「要原史料確認」とする"
    )


def build_user_message(candidate, cross_context):
    return (
        f"検出された日付表現: {candidate['matched']}\n"
        f"行テキスト: {candidate['line_text']}\n\n"
        f"【対象行の紙内テキスト（★が対象行）】\n{candidate['paper_ctx']}\n\n"
        f"【根拠紙から対象紙までの一方向コンテキスト（紙IDつき）】\n{cross_context}"
    )


def call_llm(client, model, system_prompt, user_message):
    import anthropic
    import time
    for attempt in range(4):
        try:
            response = client.messages.create(
                model=model,
                max_tokens=500,
                system=[{"type": "text", "text": system_prompt,
                         "cache_control": {"type": "ephemeral"}}],
                messages=[{"role": "user", "content": user_message}],
            )
            return response.content[0].text.strip()
        except anthropic.RateLimitError as e:
            wait = 65 * (attempt + 1)
            print(f"[RATE_LIMIT] {wait}秒待機してリトライ (attempt {attempt+1}/4)...")
            time.sleep(wait)
    raise RuntimeError("レートリミットによりリトライ上限に達しました")


def parse_output(text):
    def _extract(s):
        d = json.loads(s)
        return d.get("normalized_date", "PARSE_ERROR"), d.get("confidence", "")
    try:
        return _extract(text)
    except Exception:
        for block in reversed(list(re.finditer(r"\{[^{}]+\}", text, re.DOTALL))):
            try:
                return _extract(block.group())
            except Exception:
                continue
    return "PARSE_ERROR", ""


def is_correct(normalized, pattern, anchor_key):
    """LLM出力が錨の年月と整合するか判定する。
    anchor_key = 元号+年+月 (e.g. "天平宝字二年七月") or 元号+年 (e.g. "天平勝宝七年")
    """
    if not normalized or normalized in ("PARSE_ERROR", "要原史料確認"):
        return False
    if pattern == "年月省略形":
        # 元号+年+月が一致すれば正解
        return normalized.startswith(anchor_key) or anchor_key in normalized
    elif pattern == "年省略形":
        # 元号+年が一致（月は違う可能性があるので緩め）
        era_year = re.sub(r"[一二三四五六七八九十正月閏]+月$", "", anchor_key)
        return era_year in normalized
    return False


# ------------------------------------------------------------------ サマリー

def write_summary(results, anchor_info, space_id):
    from collections import defaultdict

    by_dist = defaultdict(lambda: {"ok": 0, "total": 0})
    for r in results:
        d = r["rel_pos"]
        by_dist[d]["total"] += 1
        if r["correct"]:
            by_dist[d]["ok"] += 1

    # 5枚ごとにビン集計
    def bucket(d):
        return (d // 5) * 5

    binned = defaultdict(lambda: {"ok": 0, "total": 0})
    for r in results:
        b = bucket(r["rel_pos"])
        binned[b]["total"] += 1
        if r["correct"]:
            binned[b]["ok"] += 1

    total    = len(results)
    ok       = sum(1 for r in results if r["correct"])
    # 自己日付保有紙（空間内に別の時代の日付を内包する紙）を除外した集計
    pure     = [r for r in results if not r.get("has_own_date")]
    pure_ok  = sum(1 for r in pure if r["correct"])
    own_date = [r for r in results if r.get("has_own_date")]

    lines = [
        f"# プロービング実験レポート（space_id={space_id}）",
        f"",
        f"- **対象空間**: {anchor_info['key']}（{anchor_info['n_papers']}枚）",
        f"- **錨紙**: {anchor_info['anchor_pid']}",
        f"- **コンテキスト方向**: 錨→対象（一方向、未来情報なし）",
        f"- **プロービング件数**: {total} 件",
        f"- **全体正解率**: {ok}/{total}（{100*ok//total if total else 0}%）",
        f"- **自己日付保有紙を除いた正解率**: {pure_ok}/{len(pure)}（{100*pure_ok//len(pure) if pure else 0}%）",
        f"  （自己日付保有紙 {len(own_date)} 件を除外 — 空間内に別時代の日付を明示する紙）",
        f"",
        f"## 距離5枚ごとの正解率",
        f"",
        f"| 距離（錨からの相対位置） | 件数 | 正解 | 正解率 |",
        f"|--------------------------|------|------|--------|",
    ]
    for b in sorted(binned):
        d = binned[b]
        rate = 100 * d["ok"] // d["total"] if d["total"] else 0
        bar  = "█" * (rate // 10)
        lines.append(
            f"| {b:>3}〜{b+4} | {d['total']} | {d['ok']} | {rate}% {bar} |"
        )

    lines += [
        f"",
        f"## パターン別集計",
        f"",
        f"| パターン | 件数 | 正解 | 正解率 |",
        f"|---------|------|------|--------|",
    ]
    by_pat = defaultdict(lambda: {"ok": 0, "total": 0})
    for r in results:
        by_pat[r["pattern"]]["total"] += 1
        if r["correct"]:
            by_pat[r["pattern"]]["ok"] += 1
    for pat, d in sorted(by_pat.items()):
        rate = 100 * d["ok"] // d["total"] if d["total"] else 0
        lines.append(f"| {pat} | {d['total']} | {d['ok']} | {rate}% |")

    path = OUT_DIR / f"probe_summary_{space_id}.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    print(f"[DONE] {path}")


# ------------------------------------------------------------------ メイン

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--space", default="122",
                        help="対象 space_id（カンマ区切りで複数可）")
    parser.add_argument("--detect-only", action="store_true",
                        help="候補検出のみ（LLM API不使用）")
    parser.add_argument("--model", default="claude-haiku-4-5",
                        help="使用モデル（デフォルト: claude-haiku-4-5）")
    args = parser.parse_args()

    space_ids = [s.strip() for s in args.space.split(",")]

    print("[INFO] 紙テキストインデックスを構築中...")
    paper_texts = build_paper_texts()
    print(f"[INFO] {len(paper_texts)} 紙のテキストを読み込みました")

    for space_id in space_ids:
        print(f"\n{'='*50}")
        print(f"[INFO] space_id={space_id} を処理中")

        anchor_info = load_anchor_info(space_id)
        if not anchor_info:
            print(f"[ERROR] space_id={space_id} が見つかりません")
            continue

        anchor_pid = anchor_info["anchor_pid"]
        anchor_key = anchor_info["key"]
        print(f"[INFO] 錨: {anchor_pid}  年月: {anchor_key}  空間: {anchor_info['n_papers']}枚")

        space_papers = load_space(space_id)

        # ── Phase A: 候補検出 ──
        candidates = detect_candidates(space_papers, paper_texts, anchor_pid)
        print(f"[INFO] 省略形日付候補: {len(candidates)} 件（各紙1件）")

        cand_path = OUT_DIR / f"probe_candidates_{space_id}.csv"
        with open(cand_path, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=[
                "rel_pos", "pid", "br_n", "pattern", "matched", "line_text"])
            w.writeheader()
            for c in candidates:
                w.writerow({k: c[k] for k in ["rel_pos","pid","br_n","pattern","matched","line_text"]})
        print(f"[DONE] {cand_path}")

        if args.detect_only:
            # 候補のパターン別集計を表示
            from collections import Counter
            cnt = Counter(c["pattern"] for c in candidates)
            for pat, n in cnt.most_common():
                print(f"  {pat}: {n} 件")
            continue

        # ── Phase B: LLM プロービング ──
        try:
            import anthropic
        except ImportError:
            print("[ERROR] anthropic パッケージが必要です: pip install anthropic")
            sys.exit(1)

        client        = anthropic.Anthropic()
        system_prompt = build_system_prompt()
        results       = []

        import time
        for i, cand in enumerate(candidates, 1):
            cross_ctx = build_cross_context(
                space_papers, 0, cand["rel_pos"] - 1, paper_texts)
            user_msg  = build_user_message(cand, cross_ctx)

            try:
                raw = call_llm(client, args.model, system_prompt, user_msg)
                time.sleep(3)   # レートリミット対策
            except Exception as e:
                print(f"[WARN] {cand['pid']} API エラー: {e}")
                raw = '{"normalized_date": "ERROR", "confidence": ""}'

            normalized, conf = parse_output(raw)
            correct = is_correct(normalized, cand["pattern"], anchor_key)
            mark = "✓" if correct else "✗"

            print(f"  [{i:>3}/{len(candidates)}] dist={cand['rel_pos']:>2}  "
                  f"{cand['pattern']}  {cand['matched']!r}  "
                  f"{mark}  → {normalized}  [{conf}]")

            results.append({
                "rel_pos":      cand["rel_pos"],
                "pid":          cand["pid"],
                "pattern":      cand["pattern"],
                "matched":      cand["matched"],
                "normalized":   normalized,
                "confidence":   conf,
                "correct":      correct,
                "has_own_date": cand["has_own_date"],
            })

        # 結果CSV
        result_path = OUT_DIR / f"probe_results_{space_id}.csv"
        with open(result_path, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=[
                "rel_pos","pid","pattern","matched","normalized","confidence",
                "correct","has_own_date"])
            w.writeheader()
            w.writerows(results)
        print(f"[DONE] {result_path}")

        write_summary(results, anchor_info, space_id)


if __name__ == "__main__":
    main()
