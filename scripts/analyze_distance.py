#!/usr/bin/env python3
"""
analyze_distance.py  (Phase 2: 3パターン比較)
略称形・年省略形・年月省略形の条件D実験で使われた根拠紙までの
実測距離を計算し、パターン比較SVGを生成する。

Usage:
    python scripts/analyze_distance.py

Output:
    outputs/distance_analysis_pattern_comparison.svg
"""

import csv
import re
from pathlib import Path
from collections import defaultdict

BASE_DIR    = Path(__file__).parent.parent
SOURCES_DIR = BASE_DIR / "sources" / "dai_xml_final2"
CSV_PATH    = BASE_DIR / "outputs" / "gold_standard_sorted.csv"
SVG_PATH    = BASE_DIR / "outputs" / "distance_analysis_pattern_comparison.svg"

PRED_FILES = {
    "略称形":   BASE_DIR / "outputs" / "llm_predictions_D_略称形_sonnet_4_6.csv",
    "年省略形": BASE_DIR / "outputs" / "llm_predictions_D_年省略形_sonnet_4_6.csv",
}

# 年月省略形：CSVが複数回上書きされているためハードコード
EVIDENCE_OVERRIDE = {
    "27": (True,  []),
    "28": (True,  ["kid:609060021"]),
    "25": (True,  ["kid:608130011"]),
    "32": (True,  ["kid:608130011"]),
    "35": (True,  ["kid:608130011"]),
    "43": (True,  ["kid:608060051", "kid:626080011"]),
    "15": (True,  ["kid:643050032", "kid:608110011"]),
    "62": (True,  ["kid:643050032"]),
    "99": (True,  ["kid:608100011", "kid:607060011"]),
    "44": (True,  ["kid:607060011", "kid:607060031", "kid:607060041",
                   "kid:634100092", "kid:608100011"]),
    "91": (True,  ["kid:607060061", "kid:634100082", "kid:608100011"]),
    "9":  (True,  ["kid:608040011"]),
    "81": (True,  ["kid:607050011"]),
    "8":  (True,  ["kid:607050011"]),
    "65": (True,  ["kid:607050011"]),
    "48": (True,  ["kid:607050011", "kid:643050032"]),
    "60": (True,  ["kid:643050032", "kid:608110011"]),
    "24": (True,  ["kid:608040011"]),
    "97": (True,  ["kid:607060331", "kid:608040011"]),
    "33": (True,  ["kid:608040011"]),
    "78": (False, ["kid:610270011"]),
    "95": (False, ["kid:607060401", "kid:607060391",
                   "kid:607060381", "kid:607060361"]),
}

TARGET_FILES = {
    "dai12.xml": "utf-8",
    "dai13.xml": "utf-8-sig",
}

# ------------------------------------------------------------------ XML解析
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


def build_紙_order(filename, encoding):
    xml = (SOURCES_DIR / filename).read_text(encoding=encoding, errors="replace")
    xml = re.sub(r"<!--.*?-->", "", xml, flags=re.DOTALL)
    order, seen = [], set()
    for m in _TOKEN.finditer(xml):
        if m.group(1):
            pid = _紙_id(m.group(1))
            if pid and pid not in seen:
                order.append(pid)
                seen.add(pid)
    return order


def build_all_orders():
    orders = {}
    for fname, enc in TARGET_FILES.items():
        orders[fname] = build_紙_order(fname, enc)
        print(f"[INFO] {fname}: {len(orders[fname])} 紙")
    lookup = {}
    for fname, order in orders.items():
        for i, pid in enumerate(order):
            lookup[pid] = (fname, i)
    return lookup


# ------------------------------------------------------------------ 距離計算
def calc_min_distance(target_id, evidence_ids, lookup):
    """根拠紙IDリストのうち、対象紙に最も近いものの距離を返す。
    同一ファイルにない場合はスキップ。証拠なし（同一紙）は 0 を返す。"""
    if not evidence_ids:
        return 0
    if target_id not in lookup:
        return None
    t_file, t_pos = lookup[target_id]
    dists = []
    for eid in evidence_ids:
        if eid in lookup:
            e_file, e_pos = lookup[eid]
            if e_file == t_file:
                dists.append(abs(t_pos - e_pos))
    return min(dists) if dists else None


# ------------------------------------------------------------------ データ読み込み
def load_gold_standard():
    return {r["id"]: r for r in csv.DictReader(open(CSV_PATH, encoding="utf-8-sig"))}


def load_pattern_records(pattern, gold, lookup):
    """パターンごとのレコード（id, distance, correct）リストを返す。"""
    records = []

    if pattern == "年月省略形":
        for sid, (correct, evidence_ids) in EVIDENCE_OVERRIDE.items():
            row = gold.get(sid)
            if row is None:
                continue
            target_id = row["紙_id"]
            dist = calc_min_distance(target_id, evidence_ids, lookup)
            records.append({"id": sid, "distance": dist, "correct": correct})

    else:
        pred_path = PRED_FILES[pattern]
        preds = {r["id"]: r for r in csv.DictReader(open(pred_path, encoding="utf-8-sig"))}
        for sid, pred in preds.items():
            row = gold.get(sid)
            if row is None:
                continue
            target_id = row["紙_id"]
            correct_date = row.get("correct_date", "").strip()
            predicted    = pred["predicted_date"].strip()
            correct      = (predicted == correct_date)
            eids_str     = pred.get("evidence_paper_ids", "")
            evidence_ids = [e.strip() for e in eids_str.split("|") if e.strip()] if eids_str else []
            dist = calc_min_distance(target_id, evidence_ids, lookup)
            records.append({"id": sid, "distance": dist, "correct": correct})

    return records


# ------------------------------------------------------------------ SVG生成
PANEL_ORDER = ["略称形", "年省略形", "年月省略形"]
LABEL_MAP   = {
    "略称形":   "略称形",
    "年省略形": "年省略形",
    "年月省略形": "年月省略形",
}
COLOR_OK = "#4caf50"
COLOR_NG = "#f44336"
COLOR_CUM = "#1565c0"


def make_comparison_svg(all_records):
    n_panels = len(PANEL_ORDER)
    PANEL_W  = 270
    PANEL_H  = 300
    ML, MR, MT, MB = 48, 18, 52, 58
    GAP = 16
    TITLE_H = 36

    W = n_panels * PANEL_W + (n_panels - 1) * GAP + 20
    H = TITLE_H + PANEL_H + 30

    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}">',
        '<rect width="100%" height="100%" fill="#fafafa"/>',
        f'<text x="{W//2}" y="24" text-anchor="middle" '
        f'font-size="14" font-weight="bold" fill="#222">'
        f'条件D 根拠紙までの実測距離分布（省略パターン別比較）</text>',
    ]

    for pi, pattern in enumerate(PANEL_ORDER):
        records = all_records.get(pattern, [])
        px = 10 + pi * (PANEL_W + GAP)
        py = TITLE_H

        bins_ok  = defaultdict(int)
        bins_ng  = defaultdict(int)
        no_dist  = 0
        for r in records:
            d = r["distance"]
            if d is None:
                no_dist += 1
            elif r["correct"]:
                bins_ok[d] += 1
            else:
                bins_ng[d] += 1

        all_dists = sorted(set(bins_ok) | set(bins_ng))
        max_dist  = max(all_dists) if all_dists else 0
        max_count = max((bins_ok[d] + bins_ng[d] for d in all_dists), default=1)
        total    = len(records)
        n_ok     = sum(bins_ok.values())

        chart_w = PANEL_W - ML - MR
        chart_h = PANEL_H - MT - MB
        ax_x    = px + ML
        ax_y_b  = py + MT + chart_h   # y座標・底辺
        ax_y_t  = py + MT             # y座標・頂辺

        x_scale = chart_w / max(max_dist + 1.5, 1)
        y_scale = chart_h / (max_count + 0.5)
        bar_w   = max(8, int(x_scale) - 4)

        # パネル背景
        lines.append(
            f'<rect x="{px}" y="{py}" width="{PANEL_W}" height="{PANEL_H}" '
            f'fill="white" stroke="#ccc" stroke-width="0.8" rx="4"/>'
        )

        # パネルタイトル行
        pct = int(100 * n_ok / total) if total else 0
        lines.append(
            f'<text x="{px + PANEL_W//2}" y="{py+16}" '
            f'text-anchor="middle" font-size="12" font-weight="bold" fill="#333">'
            f'{LABEL_MAP[pattern]}（{total}件）</text>'
        )
        lines.append(
            f'<text x="{px + PANEL_W//2}" y="{py+31}" '
            f'text-anchor="middle" font-size="10" fill="#666">'
            f'正解率 {n_ok}/{total}（{pct}%）</text>'
        )

        # 軸
        lines.append(
            f'<line x1="{ax_x}" y1="{ax_y_t}" x2="{ax_x}" y2="{ax_y_b}" '
            f'stroke="#555" stroke-width="1.5"/>'
        )
        lines.append(
            f'<line x1="{ax_x}" y1="{ax_y_b}" x2="{ax_x+chart_w}" y2="{ax_y_b}" '
            f'stroke="#555" stroke-width="1.5"/>'
        )

        # Y軸ラベル
        lines.append(
            f'<text x="{ax_x-12}" y="{ax_y_t + chart_h//2}" '
            f'text-anchor="middle" font-size="10" fill="#666" '
            f'transform="rotate(-90,{ax_x-12},{ax_y_t + chart_h//2})">件数</text>'
        )

        # X軸ラベル
        lines.append(
            f'<text x="{ax_x + chart_w//2}" y="{ax_y_b + MB - 8}" '
            f'text-anchor="middle" font-size="9" fill="#666">距離（枚数）</text>'
        )

        # Y軸目盛
        for n in range(0, max_count + 2):
            yy = ax_y_b - n * y_scale
            if ax_y_t - 2 <= yy <= ax_y_b + 2:
                lines.append(
                    f'<line x1="{ax_x-3}" y1="{yy:.1f}" '
                    f'x2="{ax_x+chart_w}" y2="{yy:.1f}" '
                    f'stroke="#e0e0e0" stroke-width="1" stroke-dasharray="3,2"/>'
                )
                lines.append(
                    f'<text x="{ax_x-6}" y="{yy+3:.1f}" '
                    f'text-anchor="end" font-size="9" fill="#666">{n}</text>'
                )

        # バー描画
        x_tick_step = max(1, max_dist // 5)
        for d in range(0, max_dist + 1):
            n_ok_d = bins_ok[d]
            n_ng_d = bins_ng[d]
            bx = ax_x + (d + 0.5) * x_scale - bar_w / 2

            # 正解（緑）
            if n_ok_d > 0:
                bh = n_ok_d * y_scale
                by = ax_y_b - n_ok_d * y_scale
                lines.append(
                    f'<rect x="{bx:.1f}" y="{by:.1f}" '
                    f'width="{bar_w}" height="{bh:.1f}" '
                    f'fill="{COLOR_OK}" opacity="0.85" rx="2"/>'
                )
                if n_ok_d <= 9:
                    lines.append(
                        f'<text x="{bx + bar_w/2:.1f}" y="{by-3:.1f}" '
                        f'text-anchor="middle" font-size="9" fill="#2e7d32">{n_ok_d}</text>'
                    )

            # 誤答（赤）スタック上
            if n_ng_d > 0:
                bh = n_ng_d * y_scale
                by = ax_y_b - (n_ok_d + n_ng_d) * y_scale
                lines.append(
                    f'<rect x="{bx:.1f}" y="{by:.1f}" '
                    f'width="{bar_w}" height="{bh:.1f}" '
                    f'fill="{COLOR_NG}" opacity="0.85" rx="2"/>'
                )

            # X軸目盛ラベル（間引き）
            if d == 0 or d == max_dist or d % x_tick_step == 0:
                lines.append(
                    f'<text x="{ax_x + (d+0.5)*x_scale:.1f}" y="{ax_y_b+13}" '
                    f'text-anchor="middle" font-size="9" fill="#555">{d}</text>'
                )

        # 累積折れ線（正解のみ）
        cum = 0
        pts = []
        for d in range(0, max_dist + 1):
            cum += bins_ok[d]
            cx_ = ax_x + (d + 0.5) * x_scale
            cy_ = ax_y_b - cum * y_scale
            pts.append(f"{cx_:.1f},{cy_:.1f}")
        if pts:
            lines.append(
                f'<polyline points="{" ".join(pts)}" '
                f'fill="none" stroke="{COLOR_CUM}" stroke-width="1.8" '
                f'stroke-dasharray="5,2" opacity="0.85"/>'
            )

        # 統計テキスト
        ok_dists = [r["distance"] for r in records if r["correct"] and r["distance"] is not None]
        ng_dists = [r["distance"] for r in records if not r["correct"] and r["distance"] is not None]
        stat_y = ax_y_b + 26
        if ok_dists:
            avg_v = sum(ok_dists) / len(ok_dists)
            max_v = max(ok_dists)
            lines.append(
                f'<text x="{px + PANEL_W//2}" y="{stat_y}" '
                f'text-anchor="middle" font-size="9" fill="#444">'
                f'正解: 平均 {avg_v:.1f} 枚 / 最大 {max_v} 枚</text>'
            )
        if ng_dists:
            avg_ng = sum(ng_dists) / len(ng_dists)
            lines.append(
                f'<text x="{px + PANEL_W//2}" y="{stat_y+13}" '
                f'text-anchor="middle" font-size="9" fill="#c62828">'
                f'誤答: 平均 {avg_ng:.1f} 枚</text>'
            )
        if no_dist:
            lines.append(
                f'<text x="{px + PANEL_W//2}" y="{stat_y+26}" '
                f'text-anchor="middle" font-size="9" fill="#888">'
                f'距離計算不能: {no_dist} 件</text>'
            )

    # 凡例（SVG右下）
    lx = W - 180
    ly = H - 22
    lines += [
        f'<rect x="{lx}" y="{ly}" width="10" height="10" fill="{COLOR_OK}" rx="1"/>',
        f'<text x="{lx+14}" y="{ly+9}" font-size="10" fill="#333">正解</text>',
        f'<rect x="{lx+50}" y="{ly}" width="10" height="10" fill="{COLOR_NG}" rx="1"/>',
        f'<text x="{lx+64}" y="{ly+9}" font-size="10" fill="#333">誤答</text>',
        f'<line x1="{lx+100}" y1="{ly+5}" x2="{lx+113}" y2="{ly+5}" '
        f'stroke="{COLOR_CUM}" stroke-width="1.8" stroke-dasharray="4,2"/>',
        f'<text x="{lx+117}" y="{ly+9}" font-size="10" fill="#333">正解累積</text>',
    ]

    lines.append('</svg>')
    return "\n".join(lines)


# ------------------------------------------------------------------ メイン
def main():
    lookup = build_all_orders()
    gold   = load_gold_standard()

    all_records = {}
    for pattern in PANEL_ORDER:
        records = load_pattern_records(pattern, gold, lookup)
        all_records[pattern] = records

        ok_dists = [r["distance"] for r in records if r["correct"] and r["distance"] is not None]
        ng_dists = [r["distance"] for r in records if not r["correct"] and r["distance"] is not None]
        n_ok = sum(1 for r in records if r["correct"])
        total = len(records)

        print(f"\n--- {pattern} ({total}件) ---")
        print(f"{'id':>4}  {'正解':>4}  {'距離':>5}")
        for r in sorted(records, key=lambda x: int(x["id"])):
            mark = "✓" if r["correct"] else "✗"
            dist_str = str(r["distance"]) if r["distance"] is not None else "N/A"
            print(f"  {r['id']:>4}  {mark:>4}  {dist_str:>5}")

        print(f"正解率: {n_ok}/{total}")
        if ok_dists:
            print(f"正解 平均距離: {sum(ok_dists)/len(ok_dists):.1f} 枚  最大: {max(ok_dists)} 枚")
        if ng_dists:
            print(f"誤答 平均距離: {sum(ng_dists)/len(ng_dists):.1f} 枚")

    svg = make_comparison_svg(all_records)
    SVG_PATH.write_text(svg, encoding="utf-8")
    print(f"\n[DONE] → {SVG_PATH}")


if __name__ == "__main__":
    main()
