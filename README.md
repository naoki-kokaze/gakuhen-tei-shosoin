# Shōsōin Date Normalisation

Code, gold standard, and results supporting:

> Naoki Kokaze, Satoru Nakamura, Ayano Kokaze, and Makoto Goto, "Date Normalisation at Semantic Document Boundaries: LLM Capabilities and Limits in Historical TEI Encoding," presented at TEI2026, Vancouver. B03 Team, Grant in Aid for Transformative Research Areas (A) "Establishing the Digital History."

Poster: [`publications/poster_tei2026_vancouver.pdf`](publications/poster_tei2026_vancouver.pdf)

## Summary

TEI date encoding (`<date when="...">`) requires a complete date value, but historical
administrative documents routinely omit or abbreviate era, year, and month. This project
tests whether an LLM (Claude Sonnet 4.6, zero-shot) can normalise dates in the Shōsōin
documents — 8th-century ledgers from the Tōdaiji sutra-copying office — and identifies
where automated inference succeeds, where it needs a targeted context fix ("anchor
injection"), and where it structurally cannot succeed without human review.

Full method, metric (ΔC), and results are on the poster above. This repository holds the
supporting artefacts referenced there:

- **`scripts/`** — the annotation, sampling, evaluation, and standoff-generation pipeline
  (`extract_dates.py` → `sample_gold.py` → `add_context.py` → `run_llm.py` →
  `evaluate_gold.py`, plus supporting analysis scripts)
- **`outputs/`** — gold standard, LLM predictions per condition (A–D), evaluation results,
  distance-metric figures, and TEI standoff annotations
- **`docs/annotation_guidelines_date_normalization.md`** — the annotation guideline
  supplied to the LLM as a system prompt

## Data note

The underlying source documents are the Historiographical Institute (The University of
Tokyo)'s **DAI-XML** edition of the Shōsōin documents (大日本古文書, dai_xml series) and
are **not redistributed here** — they remain the Institute's dataset. Where a results file
originally carried a multi-line verbatim excerpt from that source (a `context` /
`context_excerpt` column), a `*_public.csv` version has this column removed; only IDs,
matched-date strings, and derived annotations are included. Short single-phrase date
strings needed to identify a specific case (e.g. `line_text` in the gold standard) are
retained.

## Model & experimental conditions

| Condition | Context scope | Guideline |
|---|---|---|
| A | Line text only | Brief (4 rules) |
| B | Same physical sheet | Brief (4 rules) |
| C | Same physical sheet | Full guideline |
| D | CONTENTS unit + anchor injection | Full guideline |

Model: Claude Sonnet 4.6 (and Haiku 4.5 for a comparison condition), zero-shot — no
fine-tuning, no demonstration examples.

## License

- Code (`scripts/`): [MIT](LICENSE)
- Data and documentation (`outputs/`, `docs/`, `publications/`): [CC BY 4.0](LICENSE-DATA)

## Citation

If you use this code or data, please cite the poster above. A full paper is in
preparation.
