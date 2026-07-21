"""
条件Dゴールド67件をCONTENTSユニットに照合する
"""
import re
import csv
from collections import Counter

SRC = "/Users/naoki_kokaze/Documents/GitHub/studio/学変TEI/sources/dai_xml_final2"
GOLD = "/Users/naoki_kokaze/Documents/GitHub/studio/学変TEI/outputs/gold_standard_annotated.csv"
OUT  = "/Users/naoki_kokaze/Documents/GitHub/studio/学変TEI/outputs/contents_crossref.md"


def parse_contents(filepath, file_label):
    with open(filepath, encoding="utf-8") as f:
        content = f.read()

    paper_positions = []
    for m in re.finditer(r'<紙(?:\s+kid="([^"]*)"|\s+did="([^"]*)")', content):
        kid = m.group(1) if m.group(1) else f'did:{m.group(2)}'
        paper_positions.append((m.start(), kid))

    def header_paper_at(pos):
        cur = None
        for ppos, pid in paper_positions:
            if ppos <= pos:
                cur = pid
            else:
                break
        return cur

    opens = [(m.start(), int(m.group(1)))
              for m in re.finditer(r'<!--<CONTENTS ID="(\d+)">-->', content)]
    closes = [m.start() for m in re.finditer(r'<!--</CONTENTS>-->', content)]

    units = []
    ci = 0
    for open_pos, cid in opens:
        while ci < len(closes) and closes[ci] < open_pos:
            ci += 1
        if ci >= len(closes):
            break
        close_pos = closes[ci]

        header = header_paper_at(open_pos)
        segment = content[open_pos:close_pos]
        inner = re.findall(r'<紙 kid="([^"]+)"', segment)

        all_papers = []
        if header:
            all_papers.append(header)
        all_papers += [p for p in inner if p != header]

        # ヘッダ行テキスト（文書名）を取得
        title_m = re.search(r'○([^\n<]{1,40})', segment)
        title = title_m.group(1).strip() if title_m else ""

        units.append({
            "file": file_label,
            "contents_id": cid,
            "n_papers": len(all_papers),
            "papers": all_papers,
            "title": title,
        })
        ci += 1
    return units


def main():
    d13 = parse_contents(f"{SRC}/dai13.xml", "dai13")
    d12 = parse_contents(f"{SRC}/dai12.xml", "dai12")
    all_units = d13 + d12

    # 紙ID → unit 逆引き（複数紙unitのみ）
    pid2unit = {}
    for u in all_units:
        if u["n_papers"] >= 2:
            for pid in u["papers"]:
                pid2unit[pid] = u

    multi_units = [u for u in all_units if u["n_papers"] >= 2]
    print(f"複数紙CONTENTSユニット: {len(multi_units)}")
    print(f"収録紙の延べ数: {sum(u['n_papers'] for u in multi_units)}")

    # 条件Dゴールドロード
    gold = []
    with open(GOLD, encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            if row["pattern_type"] in ("年省略形", "年月省略形", "略称形") and row["confirmed"] == "TRUE":
                gold.append(row)
    print(f"条件Dゴールド件数: {len(gold)}")

    # 照合
    matched, unmatched = [], []
    for g in gold:
        pid = g["紙_id"].replace("kid:", "")
        u = pid2unit.get(pid)
        if u:
            matched.append((g, u))
        else:
            unmatched.append(g)

    print(f"\nCONTENTS複数紙ユニット内: {len(matched)} 件")
    print(f"CONTENTS外: {len(unmatched)} 件")

    print("\n--- パターン別（CONTENTS内）---")
    for k, v in Counter(g["pattern_type"] for g, _ in matched).items():
        print(f"  {k}: {v}")

    print("\n--- ユニット別 ---")
    unit_cases = {}
    for g, u in matched:
        key = (u["file"], u["contents_id"], u["n_papers"], u["title"])
        unit_cases.setdefault(key, []).append(g)

    for (f, cid, np, title), cases in sorted(unit_cases.items(), key=lambda x: -len(x[1])):
        ids = [c["id"] for c in cases]
        pats = [c["pattern_type"] for c in cases]
        print(f"  {f} #{cid} ({np}枚)「{title}」: {len(cases)}件 ケースID={ids}")
        for c in cases:
            print(f"    #{c['id']} {c['紙_id']} {c['pattern_type']} 「{c['matched_date']}」→ {c['correct_date']}")

    print("\n--- CONTENTS外ケース ---")
    for g in unmatched:
        print(f"  #{g['id']} {g['紙_id']} {g['pattern_type']} 「{g['matched_date']}」→ {g['correct_date']}")

    # Markdown出力
    lines = ["# 条件Dゴールド × CONTENTSユニット 照合レポート\n"]
    lines.append(f"- 条件Dゴールド総数: **{len(gold)}件**")
    lines.append(f"- 複数紙CONTENTSユニット内: **{len(matched)}件**")
    lines.append(f"- CONTENTS外: **{len(unmatched)}件**\n")

    lines.append("## CONTENTSユニット内の件数（ユニット別）\n")
    lines.append("| ファイル | CONTENTS# | 紙数 | 文書名 | 件数 | ケースID |")
    lines.append("|---------|----------|------|------|------|---------|")
    for (f, cid, np, title), cases in sorted(unit_cases.items(), key=lambda x: -len(x[1])):
        ids = ", ".join(f"#{c['id']}" for c in cases)
        lines.append(f"| {f} | #{cid} | {np} | {title} | {len(cases)} | {ids} |")

    lines.append("\n## CONTENTS外のケース\n")
    lines.append("| ケースID | 紙ID | パターン | 対象 | 正解 |")
    lines.append("|---------|------|---------|------|------|")
    for g in unmatched:
        lines.append(f"| #{g['id']} | {g['紙_id']} | {g['pattern_type']} | {g['matched_date']} | {g['correct_date']} |")

    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(f"\n→ {OUT}")


if __name__ == "__main__":
    main()
