# JSS submission package

Manuscript for the *Journal of Systems and Software* (Elsevier), in the
`elsarticle` class, author–year references (`elsarticle-harv`).

| File | What it is |
|---|---|
| `main.tex` | Front matter (title, author, structured abstract, keywords), the required declarations, bibliography |
| `body.tex` | Sections 1–8, generated from the draft doc by `build_tex.py` (do not edit by hand; edit the doc and regenerate, or stop regenerating once you edit here) |
| `refs.bib` | 26 references, all cited; DOIs where they exist |
| `figures/` | Figures 1–5 as vector PDF (JSS wants each figure as a separate file) |
| `highlights.txt` | 5 highlights, each under 85 characters (upload as its own file, name must contain "highlights") |
| `cover_letter.md` | Cover letter |
| `check_tex.py` | Static checks: citations, labels, environments, abstract and highlight limits, open to-dos |

## Compile on Overleaf

1. Zip this folder (`paper/jss/`), then in Overleaf: **New Project → Upload Project** and choose the zip.
2. Menu → Compiler: **pdfLaTeX**; Main document: `main.tex`. Overleaf's TeX Live includes `elsarticle`.
3. Recompile. Red text marks open to-dos; there must be none left at submission.
4. Check the page count: JSS encourages fewer than 36 single-column pages (preprint layout).

## Compile locally (MiKTeX on Windows)

MiKTeX is installed (per user), with automatic package installation on.

```powershell
$env:PATH = "$env:LOCALAPPDATA\Programs\MiKTeX\miktex\bin\x64;$env:PATH"
cd paper\jss
pdflatex main.tex; bibtex main; pdflatex main.tex; pdflatex main.tex
```

Current state: compiles with no errors, no undefined citations or references and
no overfull lines; 30 pages in the 12pt preprint layout (JSS guide: under 36).

## Regenerate after editing the draft

```bash
python paper/jss/build_tex.py <doc export>.xml paper/jss/body.tex
python paper/jss/check_tex.py
```

## Before submission: what only you can supply

- Title page: affiliation, postal address, corresponding email (`main.tex`).
- Pre-registration link (AsPredicted or OSF) and the Zenodo DOI of the replication package (`main.tex`, Section 4.4, `refs.bib` entry `replication2026`, cover letter).
- Confirm the CRediT roles, funding statement and competing-interest declaration.
- **Review the generative-AI declaration** so it describes your actual use; JSS requires it before the reference list.
- Author biography, at most 100 words (the journal asks for vitae at submission).
- Declaration of competing interests: also fill in Elsevier's declarations tool during submission.
- Research data: JSS requires a data-repository link at submission (the Zenodo DOI).

## Open research to-dos in the text (red)

- Section 2.2: multivocal literature review note.
- Section 5.1: where the 0–9 background failures at 100 req/s occur (`phases.csv`).
- Section 6.1: whether any of those fall in the restarts.
- Section 6.3: Kafka Connect worker price (minor).

## Reference notes

Checked on 3 December 2026 against publisher, DOI or library records: all journal and
conference papers, the books, both Twente master's theses, Sato (2014), the Oracle price
list and cloud licensing document, AWS MSK pricing and the Bytebase RDS table.
Not opened, re-check before submission: the PostgreSQL 16 and Oracle 23ai documentation
URLs and the Liquibase and k6 release URLs. Dijkstra (2021): record only, full text not read.
