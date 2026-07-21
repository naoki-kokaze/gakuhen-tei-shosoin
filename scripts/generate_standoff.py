#!/usr/bin/env python3
"""
generate_standoff.py
条件D実験結果から TEI standOff XML（日付解決空間）を生成する。

Usage:
    # XPointer 記法（ソースXMLそのまま参照）
    python scripts/generate_standoff.py --pattern 略称形

    # 直接ID参照（add_xmlid.py 実行後）
    python scripts/generate_standoff.py --pattern 略称形 --annotated

Output:
    outputs/tei_standoff_{pattern}.xml
"""

import argparse
import csv
import re
from pathlib import Path
from xml.sax.saxutils import escape

BASE_DIR = Path(__file__).parent.parent
CSV_PATH = BASE_DIR / "outputs" / "gold_standard_sorted.csv"
PRED_DIR = BASE_DIR / "outputs"

PATTERN_PRED = {
    "略称形":    "llm_predictions_D_略称形_sonnet_4_6.csv",
    "年省略形":  "llm_predictions_D_年省略形_sonnet_4_6.csv",
    "年月省略形": "llm_predictions_D_sonnet_4_6.csv",
}

PATTERN_SUBTYPE = {
    "略称形":    "era-abbreviated",
    "年省略形":  "year-omitted",
    "年月省略形": "year-month-omitted",
}


def kid_to_xmlid(kid_str):
    """kid:608130011 → kid608130011  （XML ID として有効な形式）"""
    return re.sub(r"[:\-]", "", kid_str)


def annotated_name(source_file: str) -> str:
    """dai12.xml → dai12_annotated.xml"""
    return source_file.replace(".xml", "_annotated.xml")


def ref_br(source_file: str, br_n: str, annotated: bool) -> str:
    """<BR> への参照を返す。annotated=True なら直接ID参照、False なら XPointer。"""
    if annotated:
        return f"{annotated_name(source_file)}#{br_n}"
    return f"{source_file}#xptr(//BR[@n='{br_n}'])"


def ref_紙(source_file: str, kid: str, annotated: bool) -> str:
    """<紙> への参照を返す。kid は 'kid:XXXXXX' 形式。"""
    raw  = kid.split(":")[-1]
    attr = kid.split(":")[0]          # 'kid' or 'did'
    if annotated:
        return f"{annotated_name(source_file)}#{attr}{raw}"
    return f"{source_file}#xptr(//紙[@{attr}='{raw}'])"


def cert_tei(llm_conf):
    """LLM 確信度 → TEI @cert 値"""
    return {"high": "high", "low": "low", "uncertain": "unknown"}.get(llm_conf, "unknown")


# 年月省略形：CSVが複数回上書きされているため全22件をハードコード
# (correct, confidence, evidence_paper_ids)
EVIDENCE_OVERRIDE_年月省略形 = {
    "27": (True,  "high", []),
    "28": (True,  "high", ["kid:609060021"]),
    "25": (True,  "high", ["kid:608130011"]),
    "32": (True,  "high", ["kid:608130011"]),
    "35": (True,  "high", ["kid:608130011"]),
    "43": (True,  "high", ["kid:608060051", "kid:626080011"]),
    "15": (True,  "low",  ["kid:643050032", "kid:608110011"]),
    "62": (True,  "low",  ["kid:643050032"]),
    "99": (True,  "high", ["kid:608100011", "kid:607060011"]),
    "44": (True,  "high", ["kid:607060011", "kid:607060031", "kid:607060041",
                            "kid:634100092", "kid:608100011"]),
    "91": (True,  "high", ["kid:607060061", "kid:634100082", "kid:608100011"]),
    "9":  (True,  "high", ["kid:608040011"]),
    "81": (True,  "high", ["kid:607050011"]),
    "8":  (True,  "high", ["kid:607050011"]),
    "65": (True,  "high", ["kid:607050011"]),
    "48": (True,  "high", ["kid:607050011", "kid:643050032"]),
    "60": (True,  "high", ["kid:643050032", "kid:608110011"]),
    "24": (True,  "high", ["kid:608040011"]),
    "97": (True,  "high", ["kid:607060331", "kid:608040011"]),
    "33": (True,  "high", ["kid:608040011"]),
    "78": (False, "high", ["kid:610270011"]),
    "95": (False, "low",  ["kid:607060401", "kid:607060391",
                            "kid:607060381", "kid:607060361"]),
}


def load_data(pattern):
    gold = {}
    with open(CSV_PATH, encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            if row["pattern_type"] == pattern:
                gold[row["id"]] = row

    records = []

    if pattern == "年月省略形":
        # CSVではなくハードコードデータを使用
        for sid in sorted(EVIDENCE_OVERRIDE_年月省略形, key=lambda x: int(x)):
            row = gold.get(sid)
            if row is None:
                continue
            correct, llm_conf, evidence_ids = EVIDENCE_OVERRIDE_年月省略形[sid]
            matched_date = row["matched_date"].strip()
            correct_date = (row.get("correct_date") or matched_date).strip()
            records.append({
                "id":           sid,
                "file":         row["file"],
                "target_paper": row["紙_id"],
                "br_n":         row["br_n"],
                "matched_date": matched_date,
                "correct_date": correct_date,
                "predicted":    correct_date if correct else "（LLM誤答）",
                "cert":         cert_tei(llm_conf),
                "evidence_ids": evidence_ids,
                "is_correct":   correct,
                "cross_paper":  bool(evidence_ids),
            })
    else:
        pred_path = PRED_DIR / PATTERN_PRED[pattern]
        preds = {}
        with open(pred_path, encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                preds[row["id"]] = row

        for sid in sorted(gold, key=lambda x: int(x)):
            row  = gold[sid]
            pred = preds.get(sid)
            if not pred:
                continue
            matched_date  = row["matched_date"].strip()
            correct_date  = (row.get("correct_date") or matched_date).strip()
            predicted     = pred["predicted_date"].strip()
            llm_conf      = pred.get("confidence", "low")
            eids_str      = pred.get("evidence_paper_ids", "")
            evidence_ids  = [e.strip() for e in eids_str.split("|") if e.strip()] if eids_str else []
            records.append({
                "id":           sid,
                "file":         row["file"],
                "target_paper": row["紙_id"],
                "br_n":         row["br_n"],
                "matched_date": matched_date,
                "correct_date": correct_date,
                "predicted":    predicted,
                "cert":         cert_tei(llm_conf),
                "evidence_ids": evidence_ids,
                "is_correct":   predicted == correct_date,
                "cross_paper":  bool(evidence_ids),
            })

    return records


# ------------------------------------------------------------------ XML生成
HEADER_TMPL = """\
<?xml version="1.0" encoding="UTF-8"?>
<!--
  正倉院文書 日付解決空間 standOff 注記
  パターン: {pattern}
  生成日  : 2026-05-25
  根拠    : 条件D実験（claude-sonnet-4-6, ±15枚コンテキスト）
  件数    : {n_total}件（紙をまたぐ依存 {n_cross}件 / 同一紙解決 {n_self}件）
-->
<TEI xmlns="http://www.tei-c.org/ns/1.0">

  <teiHeader>
    <fileDesc>
      <titleStmt>
        <title>正倉院文書 日付解決空間 standOff 注記（{pattern}）</title>
      </titleStmt>
      <publicationStmt>
        <p>研究用中間成果物。公開前に人間研究者による検証を要する。</p>
      </publicationStmt>
      <sourceDesc>
        <listBibl>
          <bibl xml:id="dai12">大日本古文書 dai12.xml（天平勝宝期〜）</bibl>
          <bibl xml:id="dai13">大日本古文書 dai13.xml（天平宝字期〜）</bibl>
        </listBibl>
      </sourceDesc>
    </fileDesc>

    <encodingDesc>

      <!-- LLM を責任主体として登録 -->
      <appInfo>
        <application xml:id="llm-sonnet4-6"
                     ident="claude-sonnet-4-6"
                     version="4.6"
                     when="2026-05-25">
          <label>Claude Sonnet 4.6 (Anthropic)</label>
          <desc>条件D実験：前後±15枚コンテキストによる日付正規化・根拠紙同定。
                JSON出力形式: normalized_date / confidence / evidence_paper_ids。</desc>
        </application>
      </appInfo>

      <!-- 人間研究者を登録 -->
      <appInfo>
        <application xml:id="editor-NK">
          <label>小風尚樹</label>
          <desc>LLM 出力の検証・修正・standOff 生成スクリプト作成担当。</desc>
        </application>
      </appInfo>

      <editorialDecl>
        <p>日付マークアップは選択的。根拠日付（anchor）および省略形日付（abbreviated）
           のみを対象とし、完全形日付でかつ根拠・省略のいずれにも該当しないものは省略する。
           選択基準は LLM の evidence_paper_ids 出力に従う。</p>
        <p>{ref_note}</p>
      </editorialDecl>

    </encodingDesc>
  </teiHeader>

"""

FOOTER = "</TEI>\n"


def render_listRelation(records, pattern, annotated):
    cross = [r for r in records if r["cross_paper"]]
    lines = [
        f"  <!-- ============================================================",
        f"       1. 日付解決依存関係（紙をまたぐ {len(cross)} 件）",
        f"       active  = 根拠紙（year/month 情報を提供する紙）",
        f"       passive = 対象紙（省略形日付を含む紙）",
        f"  ============================================================= -->",
        f'  <listRelation type="dateResolutionDependency" n="{pattern}">',
    ]

    for r in cross:
        rel_id  = f"drd-{r['id']}-{kid_to_xmlid(r['target_paper'])}"
        active  = " ".join(ref_紙(r["file"], e, annotated) for e in r["evidence_ids"])
        passive = ref_紙(r["file"], r["target_paper"], annotated)

        lines.append("")
        lines.append(f"    <!-- id={r['id']} | 正規化: {r['correct_date']}"
                     f" | 根拠紙: {len(r['evidence_ids'])} 件 -->")
        lines.append(f'    <relation xml:id="{rel_id}"')
        lines.append(f'              type="dateResolutionDependency"')
        lines.append(f'              subtype="{PATTERN_SUBTYPE[pattern]}"')
        lines.append(f'              active="{active}"')
        lines.append(f'              passive="{passive}"')
        lines.append(f'              resp="#llm-sonnet4-6"')
        lines.append(f'              cert="{r["cert"]}"/>')

    lines.append("")
    lines.append("  </listRelation>")
    return "\n".join(lines)


def render_listAnnotation(records, pattern, annotated):
    target_note = "直接ID参照（#xml:id）" if annotated else "XPointer 記法"
    lines = [
        "",
        f"  <!-- ============================================================",
        f"       2. 日付注記（全 {len(records)} 件）",
        f"       target = 省略形日付が記された <BR> への参照（{target_note}）",
        f"  ============================================================= -->",
        f'  <listAnnotation type="dateNormalization" n="{pattern}">',
    ]

    for r in records:
        ann_id = f"ann-{r['id']}"
        target = ref_br(r["file"], r["br_n"], annotated)
        anchor_note = ""
        if r["evidence_ids"]:
            anchor_note = (
                f'\n        <note type="anchor-papers">'
                f'{escape(", ".join(r["evidence_ids"]))}</note>'
            )

        if not r["is_correct"]:
            date_content = (
                f'\n        <choice>'
                f'\n          <sic resp="#llm-sonnet4-6" cert="{r["cert"]}">'
                f'{escape(r["predicted"])}</sic>'
                f'\n          <corr resp="#editor-NK">要人間検証</corr>'
                f'\n        </choice>'
            )
        else:
            date_content = (
                f'\n        <note type="normalized"'
                f' resp="#llm-sonnet4-6"'
                f' cert="{r["cert"]}">{escape(r["correct_date"])}</note>'
            )

        lines.append("")
        lines.append(f'    <annotation xml:id="{ann_id}"')
        lines.append(f'               target="{target}"')
        lines.append(f'               type="date-abbreviated"')
        lines.append(f'               subtype="{PATTERN_SUBTYPE[pattern]}"')
        lines.append(f'               resp="#llm-sonnet4-6"')
        lines.append(f'               cert="{r["cert"]}">')
        lines.append(f'      <note type="original">{escape(r["matched_date"])}</note>')
        lines.append(date_content)
        lines.append(anchor_note)
        lines.append(f'    </annotation>')

    lines.append("")
    lines.append("  </listAnnotation>")
    return "\n".join(lines)


def generate(pattern, annotated):
    records = load_data(pattern)
    n_cross = sum(1 for r in records if r["cross_paper"])
    n_self  = len(records) - n_cross

    if annotated:
        ref_note = ("参照先は *_annotated.xml（add_xmlid.py 生成済み）。"
                    "&lt;BR&gt; および &lt;紙&gt; の @xml:id による直接参照。")
    else:
        ref_note = ("ソース XML の &lt;BR&gt; 要素は @xml:id を持たないため XPointer 記法を使用。"
                    "完全なリンク解決には add_xmlid.py の実行が必要。")

    header = HEADER_TMPL.format(
        pattern=pattern,
        n_total=len(records),
        n_cross=n_cross,
        n_self=n_self,
        ref_note=ref_note,
    )

    body = "\n".join([
        "  <standOff>",
        "",
        render_listRelation(records, pattern, annotated),
        render_listAnnotation(records, pattern, annotated),
        "",
        "  </standOff>",
    ])

    return header + body + "\n\n" + FOOTER


def main():
    parser = argparse.ArgumentParser(description="TEI standOff XML を生成する")
    parser.add_argument("--pattern", choices=list(PATTERN_PRED.keys()), required=True)
    parser.add_argument("--annotated", action="store_true",
                        help="*_annotated.xml への直接ID参照を使う（add_xmlid.py 実行後）")
    args = parser.parse_args()

    xml      = generate(args.pattern, args.annotated)
    suffix   = "_annotated" if args.annotated else ""
    out_path = BASE_DIR / "outputs" / f"tei_standoff_{args.pattern}{suffix}.xml"
    out_path.write_text(xml, encoding="utf-8")

    records  = load_data(args.pattern)
    n_cross  = sum(1 for r in records if r["cross_paper"])
    ref_mode = "直接ID参照" if args.annotated else "XPointer"
    print(f"[INFO] {args.pattern}: {len(records)}件（紙間依存 {n_cross}件）[{ref_mode}]")
    print(f"[DONE] → {out_path}")


if __name__ == "__main__":
    main()
