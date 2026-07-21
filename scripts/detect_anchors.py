#!/usr/bin/env python3
"""
detect_anchors.py
Stage 1: ソース XML から完全形日付（元号＋年＋月）を持つ錨紙を検出し、
         構造的解決空間（同一年月が続く範囲）を特定する。

解決空間の終端 = 元号＋年＋月の組み合わせが変わった紙の直前。

Output:
    outputs/anchor_papers.csv          -- 各解決空間の概要
    outputs/resolution_spaces_detail.csv -- 紙レベルの詳細（空間ID・役割付き）
    outputs/resolution_spaces_summary.md -- 統計レポート
"""

import csv
import re
from collections import defaultdict
from pathlib import Path

BASE_DIR    = Path(__file__).parent.parent
SOURCES_DIR = BASE_DIR / "sources" / "dai_xml_final2"
GOLD_CSV    = BASE_DIR / "outputs" / "gold_standard_sorted.csv"
PRED_DIR    = BASE_DIR / "outputs"
OUT_DIR     = BASE_DIR / "outputs"

MAX_LINES = 30

# ------------------------------------------------------------------ 正規表現

ERA_PAT = r'(?:天平(?:感宝|勝宝|宝字|神護)?|神護景雲|宝亀|天応|延暦)'
KNUM    = r'[一二三四五六七八九十廿卅元]+'

# 元号＋年（＋月）— 月は省略可（年だけでも錨として有効）
RE_ANCHOR = re.compile(
    f'({ERA_PAT})'
    f'({KNUM}年)'
    f'({KNUM}月)?'
)

# ------------------------------------------------------------------ ソースXML解析

def parse_papers():
    """ソース XML を読み込み、文書順の紙リストを返す。"""
    papers = []
    for fname, enc in [("dai12.xml", "utf-8"), ("dai13.xml", "utf-8-sig")]:
        xml = (SOURCES_DIR / fname).read_text(encoding=enc, errors="replace")
        tags  = re.findall(r"<紙([^>]*)>", xml)
        parts = re.split(r"<紙[^>]*>", xml)
        for attrs, content in zip(tags, parts[1:]):
            kid_m = re.search(r"\bkid=[\"']([^\"']+)[\"']", attrs)
            did_m = re.search(r"\bdid=[\"']([^\"']+)[\"']", attrs)
            pid = (f"kid:{kid_m.group(1)}" if kid_m
                   else f"did:{did_m.group(1)}" if did_m else None)
            if not pid:
                continue
            lines = []
            for chunk in re.split(r"<BR[^>]*/>", content)[:MAX_LINES]:
                text = re.sub(r"<[^>]+>", "", chunk).strip()
                if text:
                    lines.append(text)
            papers.append({
                "pid":   pid,
                "pos":   len(papers),
                "fname": fname,
                "text":  "\n".join(lines),
            })

    print(f"[INFO] 紙数: {len(papers)} 件")
    return papers


def detect_anchor(text):
    """テキストから最初の元号＋年（＋月）を検出する。
    Returns: (era, year, month, era_year_key, era_year_month_key, excerpt) or None
    """
    m = RE_ANCHOR.search(text)
    if not m:
        return None
    era   = m.group(1)
    year  = m.group(2)
    month = m.group(3) or ""
    # 比較用キー
    era_year_key       = era + year            # 年レベル（年省略形の解決空間）
    era_year_month_key = era + year + month    # 年月レベル（年月省略形の解決空間）
    excerpt = text[max(0, m.start()-10): m.end()+20].replace("\n", " ")
    return era, year, month, era_year_key, era_year_month_key, excerpt


# ------------------------------------------------------------------ 解決空間構築

def build_spaces(papers, split_on="year_month"):
    """構造的解決空間を構築する。

    split_on="year"       : 元号＋年が変わったら新空間（年省略形向け）
    split_on="year_month" : 元号＋年＋月が変わったら新空間（年月省略形向け）

    Returns: list of space dicts
    """
    # 各紙の錨情報を付与
    for p in papers:
        result = detect_anchor(p["text"])
        if result:
            (p["a_era"], p["a_year"], p["a_month"],
             p["a_ym_key"], p["a_ymo_key"], p["a_excerpt"]) = result
        else:
            p["a_era"] = p["a_year"] = p["a_month"] = None
            p["a_ym_key"] = p["a_ymo_key"] = p["a_excerpt"] = None

    spaces  = []
    current = None   # 現在アクティブな錨 dict
    members = []     # 現在の空間に属する紙

    for p in papers:
        if p["a_era"]:
            key = p["a_ymo_key"] if split_on == "year_month" else p["a_ym_key"]
            curr_key = current["key"] if current else None

            if key != curr_key:
                # 年月（または年）が変わった → 前の空間を確定
                if current and members:
                    spaces.append({"anchor": current, "papers": list(members)})
                current = {
                    "pid":     p["pid"],
                    "pos":     p["pos"],
                    "fname":   p["fname"],
                    "era":     p["a_era"],
                    "year":    p["a_year"],
                    "month":   p["a_month"],
                    "key":     key,
                    "excerpt": p["a_excerpt"],
                }
                members = [p]
            else:
                # 同じ年月 → 空間継続
                members.append(p)
        elif current:
            # 日付なし紙 → 現在の空間に含める
            members.append(p)
        # 最初の錨が現れる前の紙は無視（どの空間にも属さない）

    if current and members:
        spaces.append({"anchor": current, "papers": list(members)})

    return spaces


# ------------------------------------------------------------------ 金標準との照合

CONDITION_D_IDS_年月 = {
    "8","9","15","24","25","27","28","32","33","35",
    "43","44","48","60","62","65","78","81","91","95","97","99",
}

def load_gold():
    """条件D実験の67件のみ返す（完全形30件は除外）。"""
    gold = {}
    with open(GOLD_CSV, encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            pat = row["pattern_type"]
            sid = row["id"]
            if pat == "完全形":
                continue
            if pat == "年月省略形" and sid not in CONDITION_D_IDS_年月:
                continue
            gold[sid] = row
    return gold


def load_evidence_ids():
    """各ゴールドケースの evidence_paper_ids を収集する（年月省略形はハードコード）。"""
    EVIDENCE_OVERRIDE_年月 = {
        "8":  ["kid:607050011"],
        "9":  ["kid:608040011"],
        "15": ["kid:643050032", "kid:608110011"],
        "24": ["kid:608040011"],
        "25": ["kid:608130011"],
        "27": [],
        "28": ["kid:609060021"],
        "32": ["kid:608130011"],
        "33": ["kid:608040011"],
        "35": ["kid:608130011"],
        "43": ["kid:608060051", "kid:626080011"],
        "44": ["kid:607060011", "kid:607060031", "kid:607060041",
               "kid:634100092", "kid:608100011"],
        "48": ["kid:607050011", "kid:643050032"],
        "60": ["kid:643050032", "kid:608110011"],
        "62": ["kid:643050032"],
        "65": ["kid:607050011"],
        "78": ["kid:610270011"],
        "81": ["kid:607050011"],
        "91": ["kid:607060061", "kid:634100082", "kid:608100011"],
        "95": ["kid:607060401", "kid:607060391", "kid:607060381", "kid:607060361"],
        "97": ["kid:607060331", "kid:608040011"],
        "99": ["kid:608100011", "kid:607060011"],
    }
    PRED = {
        "略称形":  "llm_predictions_D_略称形_sonnet_4_6.csv",
        "年省略形": "llm_predictions_D_年省略形_sonnet_4_6.csv",
    }
    evidence = {}
    for pat, fname in PRED.items():
        with open(PRED_DIR / fname, encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                raw = row.get("evidence_paper_ids", "")
                evidence[row["id"]] = [e.strip() for e in raw.split("|") if e.strip()]
    for sid, eids in EVIDENCE_OVERRIDE_年月.items():
        evidence[sid] = eids
    return evidence


def crossref(spaces, gold, evidence):
    """各解決空間にゴールドケースを関連付ける。"""
    pid_to_space = {}
    for i, s in enumerate(spaces):
        for p in s["papers"]:
            pid_to_space[p["pid"]] = i

    for s in spaces:
        s["gold_targets"]  = []  # この空間内の対象紙ケース
        s["gold_anchors"]  = []  # この空間内の紙が根拠紙として使われたケース

    for sid, row in gold.items():
        target_pid = row["紙_id"]
        si = pid_to_space.get(target_pid)
        if si is not None:
            spaces[si]["gold_targets"].append(sid)

        for eid in evidence.get(sid, []):
            ei = pid_to_space.get(eid)
            if ei is not None:
                spaces[ei]["gold_anchors"].append(sid)

    return spaces


# ------------------------------------------------------------------ 出力

def write_anchor_csv(spaces):
    path = OUT_DIR / "anchor_papers.csv"
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow([
            "space_id", "fname", "anchor_pid", "anchor_pos",
            "era", "year", "month", "key",
            "n_papers", "n_gold_targets", "n_gold_anchors",
            "anchor_excerpt",
        ])
        for i, s in enumerate(spaces):
            w.writerow([
                i,
                s["anchor"]["fname"],
                s["anchor"]["pid"],
                s["anchor"]["pos"],
                s["anchor"]["era"],
                s["anchor"]["year"],
                s["anchor"]["month"],
                s["anchor"]["key"],
                len(s["papers"]),
                len(s["gold_targets"]),
                len(s["gold_anchors"]),
                s["anchor"]["excerpt"],
            ])
    print(f"[DONE] {path}")


def write_detail_csv(spaces, gold):
    path = OUT_DIR / "resolution_spaces_detail.csv"
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow([
            "space_id", "anchor_date", "rel_pos",
            "fname", "pid", "doc_pos",
            "is_anchor", "has_own_date",
            "gold_target_ids", "gold_anchor_ids",
        ])
        anchor_pids = {s["anchor"]["pid"]: (i, s["anchor"]["key"]) for i, s in enumerate(spaces)}
        for i, s in enumerate(spaces):
            anchor_pid = s["anchor"]["pid"]
            evidence_pids = defaultdict(list)
            target_pids   = defaultdict(list)
            for sid in s["gold_targets"]:
                target_pids[gold[sid]["紙_id"]].append(sid)
            # 根拠紙は別途特定できないのでここでは空
            for j, p in enumerate(s["papers"]):
                w.writerow([
                    i,
                    s["anchor"]["key"],
                    j,
                    p["fname"],
                    p["pid"],
                    p["pos"],
                    1 if p["pid"] == anchor_pid else 0,
                    1 if p["a_era"] else 0,
                    "|".join(target_pids.get(p["pid"], [])),
                    "",
                ])
    print(f"[DONE] {path}")


def write_summary(spaces, split_on):
    sizes = [len(s["papers"]) for s in spaces]
    n_gold_t = sum(len(s["gold_targets"]) for s in spaces)
    n_gold_a = sum(len(s["gold_anchors"]) for s in spaces)
    spaces_with_gold = sum(1 for s in spaces if s["gold_targets"])

    # 日付ごとの集計
    date_stats = defaultdict(lambda: {"n_spaces": 0, "sizes": [], "gold": 0})
    for s in spaces:
        k = s["anchor"]["key"]
        date_stats[k]["n_spaces"] += 1
        date_stats[k]["sizes"].append(len(s["papers"]))
        date_stats[k]["gold"] += len(s["gold_targets"])

    lines = [
        f"# 構造的解決空間 分析レポート",
        f"",
        f"**分割基準**: {'元号＋年＋月' if split_on == 'year_month' else '元号＋年'}",
        f"",
        f"## 全体統計",
        f"",
        f"| 項目 | 値 |",
        f"|------|-----|",
        f"| 解決空間数 | {len(spaces)} |",
        f"| 最小サイズ（紙数） | {min(sizes)} |",
        f"| 最大サイズ（紙数） | {max(sizes)} |",
        f"| 平均サイズ（紙数） | {sum(sizes)/len(sizes):.1f} |",
        f"| 中央値サイズ（紙数） | {sorted(sizes)[len(sizes)//2]} |",
        f"| ゴールド対象紙を含む空間数 | {spaces_with_gold} / {len(spaces)} |",
        f"| カバーされたゴールドケース数 | {n_gold_t} / 67 |",
        f"",
        f"## 年月別の空間リスト（大きい順）",
        f"",
        f"| 年月キー | 空間数 | 合計紙数 | 最大 | 平均 | ゴールド件数 |",
        f"|---------|--------|---------|------|------|------------|",
    ]
    for key, d in sorted(date_stats.items(),
                          key=lambda x: -max(x[1]["sizes"])):
        sizes_k = d["sizes"]
        lines.append(
            f"| {key} | {d['n_spaces']} | {sum(sizes_k)} | "
            f"{max(sizes_k)} | {sum(sizes_k)/len(sizes_k):.1f} | {d['gold']} |"
        )

    lines += [
        f"",
        f"## サイズ分布（紙数ごとの空間数）",
        f"",
        f"| サイズ | 空間数 |",
        f"|--------|--------|",
    ]
    dist = defaultdict(int)
    for sz in sizes:
        bucket = (sz // 5) * 5
        dist[bucket] += 1
    for bucket in sorted(dist):
        label = f"{bucket}〜{bucket+4}"
        lines.append(f"| {label} | {dist[bucket]} |")

    lines += [
        f"",
        f"## 条件D実験との対応",
        f"",
        f"条件D実験の67件中 {n_gold_t} 件が構造的解決空間内に収まる。",
        f"根拠紙を含む空間への関連付け: {n_gold_a} 件。",
        f"",
        f"### 大規模空間（20枚以上）内のゴールドケース",
        f"",
        f"| space_id | 年月 | 空間サイズ | ゴールドケース |",
        f"|----------|------|-----------|--------------|",
    ]
    for i, s in enumerate(spaces):
        if len(s["papers"]) >= 20 and s["gold_targets"]:
            lines.append(
                f"| {i} | {s['anchor']['key']} | {len(s['papers'])} | "
                f"{', '.join(s['gold_targets'])} |"
            )

    path = OUT_DIR / "resolution_spaces_summary.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    print(f"[DONE] {path}")

    # コンソール出力
    print(f"\n{'='*50}")
    print(f"解決空間数: {len(spaces)}")
    print(f"サイズ: min={min(sizes)}, max={max(sizes)}, avg={sum(sizes)/len(sizes):.1f}")
    print(f"ゴールドケースカバー: {n_gold_t}/67 件")


# ------------------------------------------------------------------ メイン

def main():
    papers = parse_papers()
    gold   = load_gold()
    evid   = load_evidence_ids()

    print("[INFO] 年月レベルの解決空間を構築中...")
    spaces_ym = build_spaces(papers, split_on="year_month")
    spaces_ym = crossref(spaces_ym, gold, evid)

    write_anchor_csv(spaces_ym)
    write_detail_csv(spaces_ym, gold)
    write_summary(spaces_ym, split_on="year_month")

    print(f"\n[INFO] 年レベルの解決空間（参考）:")
    spaces_y = build_spaces(papers, split_on="year")
    sizes_y = [len(s["papers"]) for s in spaces_y]
    print(f"  空間数: {len(spaces_y)}, avg={sum(sizes_y)/len(sizes_y):.1f}, max={max(sizes_y)}")


if __name__ == "__main__":
    main()
