#!/usr/bin/env python3
"""
csv_to_html.py
ゴールドスタンダードCSVをブラウザ上で編集・確認できるHTMLに変換する。

機能:
    - correct_date を入力フィールドで編集可能
    - 確認済チェックボックス
    - 編集内容は localStorage に自動保存（ページ再読込後も保持）
    - 「CSVとして保存」ボタンで編集済みデータをエクスポート
    - br_n・紙_id をテーブルに表示

Usage:
    python scripts/csv_to_html.py

Output:
    outputs/gold_standard_dates.html
"""

import csv
import html
import json
from pathlib import Path

BASE_DIR    = Path(__file__).parent.parent
INPUT_CSV   = BASE_DIR / "outputs" / "gold_standard_sorted.csv"
OUTPUT_HTML = BASE_DIR / "outputs" / "gold_standard_dates.html"

PATTERN_COLOR = {
    "完全形":     "#d4edda",
    "略称形":     "#cce5ff",
    "年省略形":   "#fff3cd",
    "年月省略形": "#f8d7da",
}

# ---------------------------------------------------------------------------
# CSS
# ---------------------------------------------------------------------------
CSS = """
* { box-sizing: border-box; margin: 0; padding: 0; }
body {
    font-family: "Hiragino Mincho ProN", "Yu Mincho", "MS Mincho", serif;
    font-size: 9pt;
    color: #111;
    padding: 8mm 8mm 4mm;
}
h1 { font-size: 13pt; margin-bottom: 3mm; border-bottom: 1.5pt solid #333; padding-bottom: 2mm; }

/* ツールバー */
.toolbar {
    display: flex; align-items: center; gap: 10px;
    margin-bottom: 4mm; flex-wrap: wrap;
}
.toolbar button {
    padding: 4px 12px; font-size: 9pt; cursor: pointer;
    border: 1px solid #555; border-radius: 3px; background: #f0f0f0;
}
.toolbar button:hover { background: #ddd; }
.progress { font-size: 9pt; color: #333; margin-left: auto; }

/* 凡例 */
.legend {
    display: flex; gap: 8px; margin-bottom: 4mm;
    flex-wrap: wrap; font-size: 8pt; align-items: center;
}
.legend-box {
    width: 14px; height: 14px;
    border: 1px solid #888; display: inline-block; vertical-align: middle;
}

/* テーブル */
table { width: 100%; border-collapse: collapse; table-layout: fixed; }
col.c-id      { width: 3%; }
col.c-pat     { width: 7%; }
col.c-matched { width: 9%; }
col.c-brn     { width: 10%; }
col.c-kamid   { width: 7%; }
col.c-isdate  { width: 4%; }
col.c-correct { width: 13%; }
col.c-chk     { width: 4%; }
col.c-determ  { width: 9%; }
col.c-notes   { width: 13%; }
col.c-line    { width: 21%; }

thead th {
    background: #333; color: #fff;
    padding: 3px 4px; text-align: center;
    font-size: 8pt; border: 1px solid #555;
    position: sticky; top: 0; z-index: 10;
}
tbody td {
    padding: 3px 4px; vertical-align: top;
    border: 1px solid #bbb;
    word-break: break-all; line-height: 1.6;
}
.id-cell   { text-align: center; color: #555; font-size: 8pt; }
.pat-cell  { text-align: center; font-weight: bold; font-size: 8pt; }
.matched   { font-weight: bold; }
.brn-cell  { font-size: 7.5pt; color: #333; word-break: break-all; }
.kamid-cell{ font-size: 7.5pt; color: #333; word-break: break-all; }
.isdate-true  { color: #155724; font-weight: bold; text-align: center; }
.isdate-false { color: #721c24; font-weight: bold; text-align: center; }
.notes     { color: #555; font-size: 8pt; }
.determ-context   { color: #555; font-size: 8pt; text-align: center; }
.determ-original  { color: #842029; font-weight: bold; font-size: 8pt; text-align: center; background: #fff3cd; }

/* 入力フィールド */
.input-correct {
    width: 100%; border: 1px solid #aaa; border-radius: 2px;
    padding: 2px 4px; font-size: 8.5pt;
    font-family: inherit; background: #fff;
}
.input-correct:focus { outline: 2px solid #4a90d9; background: #f0f8ff; }
.row-confirmed .input-correct { background: #e8f5e9; border-color: #81c784; }

/* チェックボックス */
.chk-cell { text-align: center; vertical-align: middle; }
input[type=checkbox] { width: 16px; height: 16px; cursor: pointer; }
.row-confirmed { opacity: 0.85; }
.row-confirmed td { border-color: #81c784; }

/* コンテキスト行 */
.ctx-row td {
    padding: 4px 8px;
    background: #f5f5f5;
    border-top: none;
    border-bottom: 2px solid #bbb;
    font-size: 8pt; line-height: 1.7;
}
.ctx-label {
    font-weight: bold; color: #555; font-size: 7.5pt;
    white-space: nowrap; vertical-align: top;
    padding-right: 4px; width: 5%;
}
.ctx-lines { font-family: inherit; white-space: pre-wrap; }
.ctx-target {
    background: #fffacd; font-weight: bold;
    display: inline-block; width: 100%;
}

@media print {
    body { padding: 6mm; font-size: 8pt; }
    .toolbar, .legend { display: none; }
    thead { display: table-header-group; }
    thead th { position: static; }
    tr { page-break-inside: avoid; }
    .ctx-row { page-break-inside: avoid; }
    .input-correct { border: none; padding: 0; background: transparent; }
}
"""

# ---------------------------------------------------------------------------
# JavaScript
# ---------------------------------------------------------------------------
JS = """
const STORAGE_KEY = 'gold_standard_v1';

function saveAll() {
    const data = {};
    document.querySelectorAll('tr[data-id]').forEach(tr => {
        const id = tr.dataset.id;
        const inp = tr.querySelector('.input-correct');
        const chk = tr.querySelector('.chk-input');
        data[id] = {
            correct: inp ? inp.value : '',
            confirmed: chk ? chk.checked : false,
        };
    });
    localStorage.setItem(STORAGE_KEY, JSON.stringify(data));
    updateProgress();
}

function loadAll() {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return;
    const data = JSON.parse(raw);
    for (const [id, val] of Object.entries(data)) {
        const tr = document.querySelector(`tr[data-id="${id}"]`);
        if (!tr) continue;
        const inp = tr.querySelector('.input-correct');
        const chk = tr.querySelector('.chk-input');
        if (inp && val.correct !== undefined) inp.value = val.correct;
        if (chk && val.confirmed !== undefined) {
            chk.checked = val.confirmed;
            applyConfirmedStyle(tr, val.confirmed);
        }
    }
    updateProgress();
}

function applyConfirmedStyle(tr, confirmed) {
    if (confirmed) {
        tr.classList.add('row-confirmed');
        // コンテキスト行も同様に
        const next = tr.nextElementSibling;
        if (next && next.classList.contains('ctx-row')) {
            next.style.opacity = '0.75';
        }
    } else {
        tr.classList.remove('row-confirmed');
        const next = tr.nextElementSibling;
        if (next && next.classList.contains('ctx-row')) {
            next.style.opacity = '1';
        }
    }
}

function updateProgress() {
    const total = document.querySelectorAll('.chk-input').length;
    const done  = document.querySelectorAll('.chk-input:checked').length;
    document.getElementById('progress').textContent =
        `確認済: ${done} / ${total} 件`;
}

function exportCSV() {
    const raw = localStorage.getItem(STORAGE_KEY);
    const saved = raw ? JSON.parse(raw) : {};

    const rows = [];
    document.querySelectorAll('tr[data-id]').forEach(tr => {
        const id = tr.dataset.id;
        const s  = saved[id] || {};
        rows.push({
            id:           id,
            file:         tr.dataset.file,
            紙_id:        tr.dataset.kamid,
            br_n:         tr.dataset.brn,
            pattern_type: tr.dataset.pattern,
            matched_date: tr.dataset.matched,
            line_text:    tr.dataset.linetext,
            is_date:      tr.dataset.isdate,
            correct_date:    s.correct  ?? tr.dataset.correct,
            confirmed:       s.confirmed ? 'TRUE' : 'FALSE',
            determinability: tr.dataset.determ,
            notes:           tr.dataset.notes,
        });
    });

    const cols = ['id','file','紙_id','br_n','pattern_type','matched_date',
                  'line_text','is_date','correct_date','confirmed','determinability','notes'];
    const escape = v => '"' + String(v).replace(/"/g, '""') + '"';
    const csv = [
        cols.join(','),
        ...rows.map(r => cols.map(c => escape(r[c] ?? '')).join(',')),
    ].join('\\r\\n');

    const bom  = '\\uFEFF';
    const blob = new Blob([bom + csv], { type: 'text/csv;charset=utf-8' });
    const url  = URL.createObjectURL(blob);
    const a    = document.createElement('a');
    a.href     = url;
    a.download = 'gold_standard_annotated.csv';
    a.click();
    URL.revokeObjectURL(url);
}

document.addEventListener('DOMContentLoaded', () => {
    loadAll();

    // 入力・チェック変更時に自動保存
    document.querySelectorAll('.input-correct').forEach(inp => {
        inp.addEventListener('input', saveAll);
    });
    document.querySelectorAll('.chk-input').forEach(chk => {
        chk.addEventListener('change', e => {
            const tr = e.target.closest('tr[data-id]');
            applyConfirmedStyle(tr, e.target.checked);
            saveAll();
        });
    });

    document.getElementById('btn-export').addEventListener('click', exportCSV);
    document.getElementById('btn-print').addEventListener('click', () => window.print());
    document.getElementById('btn-clear').addEventListener('click', () => {
        if (!confirm('localStorageの保存データを消去します。よろしいですか？')) return;
        localStorage.removeItem(STORAGE_KEY);
        location.reload();
    });

    updateProgress();
});
"""

# ---------------------------------------------------------------------------
# HTML テンプレート
# ---------------------------------------------------------------------------
HEADER_HTML = """<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<title>ゴールドスタンダード 日付アノテーション確認表</title>
<style>{css}</style>
</head>
<body>
<h1>ゴールドスタンダード 日付アノテーション確認表</h1>

<div class="toolbar no-print">
  <button id="btn-export">CSVとして保存</button>
  <button id="btn-print">印刷</button>
  <button id="btn-clear">保存データを消去</button>
  <span class="progress" id="progress">確認済: 0 / 0 件</span>
</div>

<div class="legend">
  <strong>凡例：</strong>&nbsp;{legend}&nbsp;&nbsp;★ = 対象行
</div>

<table>
<colgroup>
  <col class="c-id"><col class="c-pat"><col class="c-matched">
  <col class="c-brn"><col class="c-kamid">
  <col class="c-isdate"><col class="c-correct"><col class="c-chk">
  <col class="c-determ"><col class="c-notes"><col class="c-line">
</colgroup>
<thead>
  <tr>
    <th>id</th><th>パターン</th><th>検出文字列</th>
    <th>br_n</th><th>紙_id</th>
    <th>is_date</th><th>correct_date</th><th>確認済</th>
    <th>determinability</th><th>notes</th><th>行テキスト（対象行）</th>
  </tr>
</thead>
<tbody>
"""


def make_legend() -> str:
    items = []
    for pat, color in PATTERN_COLOR.items():
        items.append(
            f'<span style="display:inline-flex;align-items:center;gap:4px">'
            f'<span class="legend-box" style="background:{color}"></span>'
            f'{html.escape(pat)}</span>'
        )
    return " &nbsp; ".join(items)


def make_context_html(context_raw: str) -> str:
    if not context_raw.strip():
        return ""
    lines_html = []
    for line in context_raw.split("\n"):
        escaped = html.escape(line)
        if line.startswith("★"):
            lines_html.append(f'<span class="ctx-target">{escaped}</span>')
        else:
            lines_html.append(escaped)
    return "\n".join(lines_html)


def attr(value: str) -> str:
    """HTML属性値用エスケープ（ダブルクォート内）。"""
    return value.replace("&", "&amp;").replace('"', "&quot;")


def make_rows(row: dict) -> str:
    rid       = html.escape(row["id"])
    pattern   = row["pattern_type"]
    matched   = row["matched_date"]
    brn       = row["br_n"]
    kamid     = row["紙_id"]
    line_text = row["line_text"]
    is_date   = row.get("is_date", "").strip().upper()
    correct   = row.get("correct_date", "")
    notes     = row.get("notes", "")
    context   = row.get("context", "")
    determ    = row.get("determinability", "context")

    bg = PATTERN_COLOR.get(pattern, "#fff")

    if is_date == "TRUE":
        isdate_html = '<span class="isdate-true">TRUE</span>'
    elif is_date == "FALSE":
        isdate_html = '<span class="isdate-false">FALSE</span>'
    else:
        isdate_html = ""

    # data-* 属性にメタデータを埋め込む（JS の CSV エクスポート用）
    data_attrs = (
        f'data-id="{attr(row["id"])}" '
        f'data-file="{attr(row["file"])}" '
        f'data-kamid="{attr(kamid)}" '
        f'data-brn="{attr(brn)}" '
        f'data-pattern="{attr(pattern)}" '
        f'data-matched="{attr(matched)}" '
        f'data-linetext="{attr(line_text)}" '
        f'data-isdate="{attr(is_date)}" '
        f'data-correct="{attr(correct)}" '
        f'data-determ="{attr(determ)}" '
        f'data-notes="{attr(notes)}"'
    )

    if determ == "original_required":
        determ_html = '<span class="determ-original">要原史料確認</span>'
    else:
        determ_html = '<span class="determ-context">context</span>'

    main_row = (
        f'<tr style="background:{bg}" {data_attrs}>\n'
        f'  <td class="id-cell">{rid}</td>\n'
        f'  <td class="pat-cell">{html.escape(pattern)}</td>\n'
        f'  <td class="matched">{html.escape(matched)}</td>\n'
        f'  <td class="brn-cell">{html.escape(brn)}</td>\n'
        f'  <td class="kamid-cell">{html.escape(kamid)}</td>\n'
        f'  <td>{isdate_html}</td>\n'
        f'  <td><input class="input-correct" type="text" value="{attr(correct)}" '
        f'placeholder="元号+年+月+日"></td>\n'
        f'  <td class="chk-cell"><input class="chk-input" type="checkbox"></td>\n'
        f'  <td>{determ_html}</td>\n'
        f'  <td class="notes">{html.escape(notes)}</td>\n'
        f'  <td>{html.escape(line_text)}</td>\n'
        f'</tr>\n'
    )

    ctx_html = make_context_html(context)
    if ctx_html:
        ctx_row = (
            f'<tr class="ctx-row">\n'
            f'  <td class="ctx-label">文脈</td>\n'
            f'  <td colspan="10"><div class="ctx-lines">{ctx_html}</div></td>\n'
            f'</tr>\n'
        )
    else:
        ctx_row = ""

    return main_row + ctx_row


def main() -> None:
    rows = list(csv.DictReader(open(INPUT_CSV, encoding="utf-8-sig")))

    parts = [HEADER_HTML.format(css=CSS, legend=make_legend())]
    for row in rows:
        parts.append(make_rows(row))
    parts.append(f'</tbody>\n</table>\n<script>{JS}</script>\n</body>\n</html>')

    OUTPUT_HTML.write_text("".join(parts), encoding="utf-8")
    print(f"[DONE] {len(rows)} 件 → {OUTPUT_HTML}")


if __name__ == "__main__":
    main()
