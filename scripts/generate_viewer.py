#!/usr/bin/env python3
"""
generate_viewer.py
日付解決空間の HTML インタラクティブビューア（縦型タイムライン版）を生成する。

根拠紙 → 中間紙（折りたたみ可） → 対象紙 の文書順シーケンスを可視化する。

Usage:
    python scripts/generate_viewer.py

Output:
    outputs/date_resolution_viewer.html
"""

import csv
import json
import re
from pathlib import Path

BASE_DIR    = Path(__file__).parent.parent
SOURCES_DIR = BASE_DIR / "sources" / "dai_xml_final2"
CSV_PATH    = BASE_DIR / "outputs" / "gold_standard_sorted.csv"
PRED_DIR    = BASE_DIR / "outputs"
OUT_PATH    = BASE_DIR / "outputs" / "date_resolution_viewer.html"

PATTERN_PRED = {
    "略称形":   "llm_predictions_D_略称形_sonnet_4_6.csv",
    "年省略形": "llm_predictions_D_年省略形_sonnet_4_6.csv",
}

# 年月省略形 全22件（CSV が上書きされているためハードコード）
# (is_correct, confidence, evidence_ids, wrong_prediction)
EVIDENCE_OVERRIDE = {
    "8":  (True,  "high", ["kid:607050011"], None),
    "9":  (True,  "high", ["kid:608040011"], None),
    "15": (True,  "low",  ["kid:643050032", "kid:608110011"], None),
    "24": (True,  "high", ["kid:608040011"], None),
    "25": (True,  "high", ["kid:608130011"], None),
    "27": (True,  "high", [], None),
    "28": (True,  "high", ["kid:609060021"], None),
    "32": (True,  "high", ["kid:608130011"], None),
    "33": (True,  "high", ["kid:608040011"], None),
    "35": (True,  "high", ["kid:608130011"], None),
    "43": (True,  "high", ["kid:608060051", "kid:626080011"], None),
    "44": (True,  "high", ["kid:607060011", "kid:607060031", "kid:607060041",
                            "kid:634100092", "kid:608100011"], None),
    "48": (True,  "high", ["kid:607050011", "kid:643050032"], None),
    "60": (True,  "high", ["kid:643050032", "kid:608110011"], None),
    "62": (True,  "low",  ["kid:643050032"], None),
    "65": (True,  "high", ["kid:607050011"], None),
    "78": (False, "high", ["kid:610270011"], "天平勝宝六年七月卅日"),
    "81": (True,  "high", ["kid:607050011"], None),
    "91": (True,  "high", ["kid:607060061", "kid:634100082", "kid:608100011"], None),
    "95": (False, "low",  ["kid:607060401", "kid:607060391",
                            "kid:607060381", "kid:607060361"], "天平勝宝六年八月十四日"),
    "97": (True,  "high", ["kid:607060331", "kid:608040011"], None),
    "99": (True,  "high", ["kid:608100011", "kid:607060011"], None),
}

MAX_LINES = 30  # 紙テキストの最大表示行数


# ------------------------------------------------------------------ データ構築

def build_ordered_paper_index():
    """ソース XML から文書順の紙テキストインデックスを構築する。
    Returns: (ordered_pids, pid_position, paper_texts)
      ordered_pids: 文書順の pid リスト
      pid_position: {pid: index}
      paper_texts:  {pid: text}
    """
    ordered_pids = []
    pid_position = {}
    paper_texts  = {}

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
            text = "\n".join(lines)
            pid_position[pid] = len(ordered_pids)
            ordered_pids.append(pid)
            paper_texts[pid] = text

    print(f"[INFO] 紙テキストインデックス: {len(ordered_pids)} 件")
    return ordered_pids, pid_position, paper_texts


def get_sequence(target_paper, evidence_papers, target_context,
                 ordered_pids, pid_position, paper_texts):
    """根拠紙→中間紙→対象紙 の文書順シーケンスを返す。

    Returns: list of {pid, role, text}, distance (int: 中間紙の数)
    """
    evidence_set = set(evidence_papers)

    # 同一紙解決（距離 0）
    if not evidence_papers:
        text = target_context or paper_texts.get(target_paper, "")
        return [{"pid": target_paper, "role": "target", "text": text}], 0

    # 全関連紙の文書内位置を取得
    positions = {}
    for pid in evidence_papers:
        if pid in pid_position:
            positions[pid] = pid_position[pid]
    if target_paper in pid_position:
        positions[target_paper] = pid_position[target_paper]

    if not positions:
        text = target_context or paper_texts.get(target_paper, "")
        return [{"pid": target_paper, "role": "target", "text": text}], 0

    min_pos = min(positions.values())
    max_pos = max(positions.values())

    sequence = []
    for i in range(min_pos, max_pos + 1):
        pid = ordered_pids[i]
        if pid == target_paper:
            role = "target"
            text = target_context or paper_texts.get(pid, "")
        elif pid in evidence_set:
            role = "anchor"
            text = paper_texts.get(pid, "")
        else:
            role = "intermediate"
            text = paper_texts.get(pid, "")
        sequence.append({"pid": pid, "role": role, "text": text})

    distance = sum(1 for n in sequence if n["role"] == "intermediate")
    return sequence, distance


def load_clusters(ordered_pids, pid_position, paper_texts):
    gold = {}
    with open(CSV_PATH, encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            gold[row["id"]] = row

    clusters = []

    # ── 年月省略形（ハードコード）──
    for sid in sorted(EVIDENCE_OVERRIDE, key=lambda x: int(x)):
        row = gold.get(sid)
        if not row:
            continue
        correct, conf, eids, wrong = EVIDENCE_OVERRIDE[sid]
        matched   = row["matched_date"].strip()
        correct_d = (row.get("correct_date") or matched).strip()
        context   = row.get("context", "")
        seq, dist = get_sequence(row["紙_id"], eids, context,
                                  ordered_pids, pid_position, paper_texts)
        clusters.append({
            "id":           sid,
            "pattern":      "年月省略形",
            "original":     matched,
            "normalized":   correct_d,
            "wrong_pred":   wrong,
            "cert":         conf,
            "is_correct":   correct,
            "target_paper": row["紙_id"],
            "distance":     dist,
            "same_paper":   not eids,
            "sequence":     seq,
        })

    # ── 略称形 / 年省略形（CSV）──
    for pattern, pred_file in PATTERN_PRED.items():
        preds = {}
        with open(PRED_DIR / pred_file, encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                preds[row["id"]] = row
        for sid in sorted(preds, key=lambda x: int(x)):
            row  = gold.get(sid)
            pred = preds[sid]
            if not row or row.get("pattern_type") != pattern:
                continue
            matched   = row["matched_date"].strip()
            correct_d = (row.get("correct_date") or matched).strip()
            predicted = pred["predicted_date"].strip()
            conf      = pred.get("confidence", "low")
            eids_str  = pred.get("evidence_paper_ids", "")
            eids      = [e.strip() for e in eids_str.split("|") if e.strip()] if eids_str else []
            context   = row.get("context", "")
            seq, dist = get_sequence(row["紙_id"], eids, context,
                                      ordered_pids, pid_position, paper_texts)
            clusters.append({
                "id":           sid,
                "pattern":      pattern,
                "original":     matched,
                "normalized":   correct_d,
                "wrong_pred":   predicted if predicted != correct_d else None,
                "cert":         conf,
                "is_correct":   predicted == correct_d,
                "target_paper": row["紙_id"],
                "distance":     dist,
                "same_paper":   not eids,
                "sequence":     seq,
            })

    return sorted(clusters, key=lambda x: (x["pattern"], int(x["id"])))


# ------------------------------------------------------------------ HTML

HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>正倉院文書 日付解決空間ビューア</title>
<style>
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:"Hiragino Sans","Noto Sans JP",sans-serif;background:#f0f2f5;color:#333;font-size:14px}

/* Header */
header{background:#1a237e;color:#fff;padding:14px 24px}
header h1{font-size:17px;font-weight:bold}
header p{font-size:11px;opacity:.75;margin-top:3px}

/* Tabs */
#tabs{background:#fff;border-bottom:2px solid #e0e0e0;padding:0 20px;display:flex;gap:2px}
.tab{padding:10px 18px;cursor:pointer;border:none;background:none;font-size:13px;
     color:#777;border-bottom:3px solid transparent;margin-bottom:-2px;transition:.15s}
.tab.active{color:#1a237e;border-bottom-color:#1a237e;font-weight:bold}
.tab:hover:not(.active){background:#f5f5f5}

/* Stats */
#stats{padding:6px 24px;font-size:12px;color:#888;background:#fafafa;
       border-bottom:1px solid #e5e5e5;display:flex;align-items:center;gap:12px}
#expand-all-btn{margin-left:auto;font-size:11px;padding:3px 10px;border:1px solid #ccc;
                border-radius:4px;cursor:pointer;background:#fff;color:#555}
#expand-all-btn:hover{background:#f5f5f5}

/* Grid */
#container{padding:16px 20px;display:grid;
           grid-template-columns:repeat(auto-fill,minmax(560px,1fr));gap:14px}

/* Card */
.card{background:#fff;border-radius:8px;box-shadow:0 1px 4px rgba(0,0,0,.1);
      overflow:hidden;border-left:4px solid transparent}
.card.ok {border-left-color:#43a047}
.card.err{border-left-color:#e53935}

/* Card header */
.card-header{padding:9px 14px;display:flex;align-items:center;flex-wrap:wrap;
             gap:7px;background:#fafafa;border-bottom:1px solid #eee}
.badge{font-size:10px;padding:2px 8px;border-radius:10px;font-weight:bold;color:#fff;white-space:nowrap}
.b-ryakusho{background:#1565c0}
.b-nensho  {background:#2e7d32}
.b-nentsuki{background:#e65100}
.b-high    {background:#388e3c}
.b-low     {background:#f9a825;color:#333}
.b-unknown {background:#9e9e9e}
.id-num    {font-size:11px;color:#bbb;font-family:monospace}
.date-orig {font-size:12px;color:#777;font-style:italic}
.arrow     {color:#ccc;font-size:12px}
.date-norm {font-size:13px;font-weight:bold;color:#222}
.date-wrong{text-decoration:line-through;color:#c62828;font-weight:bold}
.date-corr {color:#2e7d32;font-weight:bold}

/* Distance badge */
.dist-badge{font-size:10px;padding:2px 8px;border-radius:10px;white-space:nowrap;margin-left:auto}
.dist-badge.same {background:#e8eaf6;color:#3949ab}
.dist-badge.cross{background:#fff3e0;color:#e65100}

/* ── Timeline ── */
.sequence{padding:12px 16px 16px}

.seq-node{
  position:relative;
  padding-left:22px;
  padding-bottom:0;
  margin-left:6px;
  border-left:3px solid #e0e0e0;
}
.seq-node+.seq-node{margin-top:0}

/* Bullet dot */
.seq-node::before{
  content:'';
  position:absolute;
  left:-9px;top:7px;
  width:14px;height:14px;
  border-radius:50%;
  background:#9e9e9e;
  border:2px solid #fff;
  z-index:1;
}

/* Connector line extends from dot down; last node cuts it off */
.seq-node:last-child{border-left-color:transparent!important;padding-bottom:4px}

/* Role colors */
.seq-node.anchor          {border-left-color:#1565c0}
.seq-node.anchor::before  {background:#1565c0}
.seq-node.target          {border-left-color:#2e7d32}
.seq-node.target::before  {background:#2e7d32}
.card.err .seq-node.target{border-left-color:#c62828}
.card.err .seq-node.target::before{background:#c62828}
.seq-node.intermediate    {border-left-color:#bdbdbd}
.seq-node.intermediate::before{background:#bdbdbd}

/* Node header (expanded nodes) */
.node-hd{display:flex;align-items:center;gap:6px;padding:5px 0 5px}

/* Details/summary for intermediate */
details.seq-node>summary{
  list-style:none;
  display:flex;align-items:center;gap:6px;
  padding:5px 0 5px;
  cursor:pointer;user-select:none;
}
details.seq-node>summary::marker,
details.seq-node>summary::-webkit-details-marker{display:none}
details.seq-node>summary .tog::before{
  content:'▶';font-size:9px;color:#aaa;
  display:inline-block;transition:transform .12s;
}
details.seq-node[open]>summary .tog::before{transform:rotate(90deg)}

/* Role tags */
.role-tag{font-size:10px;padding:2px 8px;border-radius:8px;
          color:#fff;font-weight:bold;white-space:nowrap}
.rt-anchor{background:#1565c0}
.rt-target{background:#2e7d32}
.rt-target.err{background:#c62828}
.rt-inter {background:#9e9e9e}

.node-pid{font-size:11px;font-family:monospace;color:#555}

/* Text box */
.txt{font-family:monospace;font-size:11px;line-height:1.65;
     white-space:pre-wrap;max-height:220px;overflow-y:auto;
     background:#fafafa;padding:6px 8px;border-radius:4px;
     border:1px solid #e8e8e8;margin:4px 0 10px}
.txt mark{background:#fff9c4;border-radius:2px;padding:0 1px}

.no-results{text-align:center;color:#bbb;padding:48px;font-size:14px}
</style>
</head>
<body>

<header>
  <h1>正倉院文書 日付解決空間ビューア</h1>
  <p>条件D実験（claude-sonnet-4-6, ±15枚）― 根拠紙から対象紙への文書順シーケンス表示</p>
</header>

<div id="tabs">
  <button class="tab active" data-f="all">全件 <span id="c-all"></span></button>
  <button class="tab" data-f="略称形">略称形 <span id="c-r"></span></button>
  <button class="tab" data-f="年省略形">年省略形 <span id="c-n"></span></button>
  <button class="tab" data-f="年月省略形">年月省略形 <span id="c-nm"></span></button>
</div>
<div id="stats">
  <span id="stats-text"></span>
  <button id="expand-all-btn" onclick="toggleAll()">中間紙をすべて展開</button>
</div>
<div id="container"></div>

<script>
const D=CLUSTERS_JSON;

let allExpanded=false;
function toggleAll(){
  allExpanded=!allExpanded;
  document.querySelectorAll('details.seq-node').forEach(d=>d.open=allExpanded);
  document.getElementById('expand-all-btn').textContent=
    allExpanded?'中間紙をすべて折りたたむ':'中間紙をすべて展開';
}

function esc(s){
  return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;')
    .replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}
function patCls(p){return{略称形:'ryakusho',年省略形:'nensho',年月省略形:'nentsuki'}[p]||''}
function crtCls(c){return{high:'high',low:'low',uncertain:'unknown',unknown:'unknown'}[c]||'unknown'}

function fmtTxt(t,isTarget){
  const e=esc(t||'');
  return isTarget?e.replace(/(★[^\\n]+)/g,'<mark>$1</mark>'):e;
}

function seqNodeHtml(node,isErr){
  const isTarget=node.role==='target';
  const isAnchor=node.role==='anchor';
  const isInter =node.role==='intermediate';
  const textHtml=`<pre class="txt">${fmtTxt(node.text,isTarget)}</pre>`;

  if(isInter){
    return `<details class="seq-node intermediate">
  <summary><span class="tog"></span><span class="role-tag rt-inter">中間紙</span> <span class="node-pid">${esc(node.pid)}</span></summary>
  ${textHtml}
</details>`;
  }
  const rtagCls=isAnchor?'rt-anchor':('rt-target'+(isErr&&isTarget?' err':''));
  const label  =isAnchor?'根拠紙':'対象紙';
  return `<div class="seq-node ${node.role}">
  <div class="node-hd">
    <span class="role-tag ${rtagCls}">${label}</span>
    <span class="node-pid">${esc(node.pid)}</span>
  </div>
  ${textHtml}
</div>`;
}

function card(c){
  const pc=patCls(c.pattern),cc=crtCls(c.cert),isErr=!c.is_correct;
  let datePart;
  if(isErr&&c.wrong_pred){
    datePart=`<span class="date-wrong">${esc(c.wrong_pred)}</span>`
            +`<span class="arrow"> ✗→ </span>`
            +`<span class="date-corr">${esc(c.normalized)}</span>`;
  }else{
    datePart=`<span class="date-norm">${esc(c.normalized)}</span>`;
  }
  const distLabel=c.same_paper
    ?'<span class="dist-badge same">同一紙内解決</span>'
    :`<span class="dist-badge cross">中間 ${c.distance} 枚</span>`;
  const seqHtml=c.sequence.map(n=>seqNodeHtml(n,isErr)).join('\\n');
  return `<div class="card ${isErr?'err':'ok'}" data-p="${esc(c.pattern)}">
<div class="card-header">
  <span class="badge b-${pc}">${esc(c.pattern)}</span>
  <span class="id-num">#${esc(c.id)}</span>
  <span class="date-orig">${esc(c.original)}</span>
  <span class="arrow">→</span>
  ${datePart}
  <span class="badge b-${cc}">${esc(c.cert)}</span>
  ${distLabel}
</div>
<div class="sequence">${seqHtml}</div>
</div>`;
}

function render(f){
  allExpanded=false;
  document.getElementById('expand-all-btn').textContent='中間紙をすべて展開';
  const list=f==='all'?D:D.filter(c=>c.pattern===f);
  const ok=list.filter(c=>c.is_correct).length;
  const cross=list.filter(c=>!c.same_paper).length;
  const totalInter=list.reduce((s,c)=>s+c.distance,0);
  const avgInter=list.length?(totalInter/list.length).toFixed(1):0;
  document.getElementById('stats-text').textContent=
    `${list.length} 件 ／ 正解 ${ok}（${list.length?Math.round(100*ok/list.length):0}%）`
    +` ／ 紙間依存 ${cross} 件 ／ 平均中間紙数 ${avgInter} 枚`;
  document.getElementById('container').innerHTML=
    list.length?list.map(card).join(''):'<div class="no-results">該当なし</div>';
}

// タブカウント
document.getElementById('c-all').textContent=`(${D.length})`;
const nm={略称形:'r',年省略形:'n',年月省略形:'nm'};
Object.keys(nm).forEach(p=>{
  document.getElementById('c-'+nm[p]).textContent=
    '('+D.filter(c=>c.pattern===p).length+')';
});

// タブ切り替え
document.querySelectorAll('.tab').forEach(t=>{
  t.addEventListener('click',()=>{
    document.querySelectorAll('.tab').forEach(u=>u.classList.remove('active'));
    t.classList.add('active');
    render(t.dataset.f);
  });
});

render('all');
</script>
</body>
</html>"""


def main():
    ordered_pids, pid_position, paper_texts = build_ordered_paper_index()
    clusters = load_clusters(ordered_pids, pid_position, paper_texts)

    clusters_json = json.dumps(clusters, ensure_ascii=False, indent=None)
    clusters_json = clusters_json.replace("</script>", "<\\/script>")

    html = HTML_TEMPLATE.replace("CLUSTERS_JSON", clusters_json)
    OUT_PATH.write_text(html, encoding="utf-8")

    n_ok    = sum(1 for c in clusters if c["is_correct"])
    n_cross = sum(1 for c in clusters if not c["same_paper"])
    avg_d   = sum(c["distance"] for c in clusters) / len(clusters)
    print(f"[INFO] 全 {len(clusters)} 件 ／ 正解 {n_ok} 件 ／ 紙間依存 {n_cross} 件 ／ 平均中間紙数 {avg_d:.1f} 枚")
    print(f"[DONE] → {OUT_PATH}")


if __name__ == "__main__":
    main()
