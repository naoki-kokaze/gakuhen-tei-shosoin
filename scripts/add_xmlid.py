#!/usr/bin/env python3
"""
add_xmlid.py
ソース XML のコピーを outputs/ に生成し、<BR> と <紙> 要素に
@xml:id 属性を付与する。

付与規則:
  <BR n="dai12_pg0001_0001"/>  →  xml:id="dai12_pg0001_0001"
  <紙 kid="616020061">         →  xml:id="kid616020061"
  <紙 did="XXXXXX">           →  xml:id="didXXXXXX"

元ファイルは一切変更しない（sources/ をそのまま保持）。

Usage:
    python scripts/add_xmlid.py

Output:
    outputs/dai12_annotated.xml
    outputs/dai13_annotated.xml
"""

import re
from pathlib import Path

BASE_DIR    = Path(__file__).parent.parent
SOURCES_DIR = BASE_DIR / "sources" / "dai_xml_final2"
OUTPUT_DIR  = BASE_DIR / "outputs"

FILES = {
    "dai12.xml": ("utf-8",     "dai12_annotated.xml"),
    "dai13.xml": ("utf-8-sig", "dai13_annotated.xml"),
}

# ------------------------------------------------------------------ 処理関数

_RE_BR = re.compile(
    r'<BR\s+n=["\']([^"\']+)["\'](\s*/>)',
)

def add_xmlid_br(xml: str) -> tuple:
    """<BR n="VALUE"/> → <BR n="VALUE" xml:id="VALUE"/>"""

    def repl(m):
        n_val = m.group(1)
        tail  = m.group(2)          # "  />" or "/>"
        return f'<BR n="{n_val}" xml:id="{n_val}"{tail}'

    result, count = _RE_BR.subn(repl, xml)
    return result, count


_RE_KAI = re.compile(r'<紙([^>]*)>')

def add_xmlid_紙(xml: str) -> tuple:
    """<紙 kid="VALUE"> / <紙 did="VALUE"> → 末尾に xml:id="kidVALUE" を追加"""

    def repl(m):
        inner = m.group(1)

        # すでに xml:id があればスキップ
        if "xml:id" in inner:
            return m.group(0)

        kid_m = re.search(r'\bkid=["\']([^"\']+)["\']', inner)
        did_m = re.search(r'\bdid=["\']([^"\']+)["\']', inner)

        if kid_m:
            xmlid = f"kid{kid_m.group(1)}"
        elif did_m:
            xmlid = f"did{did_m.group(1)}"
        else:
            return m.group(0)      # kid/did なし → 変更しない

        return f'<紙{inner} xml:id="{xmlid}">'

    result, count = _RE_KAI.subn(repl, xml)
    return result, count


# ------------------------------------------------------------------ メイン

def process_file(src_name: str, encoding: str, dst_name: str) -> None:
    src = SOURCES_DIR / src_name
    dst = OUTPUT_DIR  / dst_name

    print(f"[INFO] {src_name} → {dst_name}")
    xml = src.read_text(encoding=encoding, errors="replace")

    xml, n_br  = add_xmlid_br(xml)
    xml, n_kai = add_xmlid_紙(xml)

    # 出力は常に utf-8（BOM なし）
    dst.write_text(xml, encoding="utf-8")
    print(f"       <BR> xml:id 付与: {n_br:,} 件")
    print(f"       <紙> xml:id 付与: {n_kai:,} 件")


def main() -> None:
    OUTPUT_DIR.mkdir(exist_ok=True)
    for src_name, (encoding, dst_name) in FILES.items():
        process_file(src_name, encoding, dst_name)
    print("[DONE]")


if __name__ == "__main__":
    main()
