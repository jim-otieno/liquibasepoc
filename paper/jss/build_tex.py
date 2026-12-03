#!/usr/bin/env python3
"""Convert the draft (the Claude doc's XML export) into the JSS elsarticle body.

    python paper/jss/build_tex.py paper.xml paper/jss/body.tex

Front matter (title, status note, abstract, keywords) and the reference list
are written by hand in main.tex; this produces the numbered sections only.
It adds what the journal requires and the doc lacks: a caption and label for
every table, a figure environment per image, and a citation of every table
and figure in the paragraph that introduces it.
"""
from __future__ import annotations

import re
import sys
import xml.etree.ElementTree as ET

TABLE_CAPTIONS = [  # in document order, after the status table (skipped)
    ("tab:rqs", "Research questions and how each is measured."),
    ("tab:related", "Related work and what each strand leaves open."),
    ("tab:phases", "Phases of the running example: schema change and application mode after each."),
    ("tab:rules", "Rules of the phase linter. Warnings do not fail the build."),
    ("tab:factors", "Factors and levels in the pilot campaigns and in the pre-registered main campaign."),
    ("tab:measures", "Measures, their sources and definitions."),
    ("tab:apparatus", "Apparatus of the pilot campaigns and of the main campaign."),
    ("tab:failed", "Median failed requests per run (whole build), main campaign, $n = 30$ per cell."),
    ("tab:tests", "Confirmatory tests (Holm correction across all 42) and exploratory results."),
    ("tab:locks", "Expand/contract under contention: lock behaviour by lock timeout (medians, 15\\,s / 60\\,s hold)."),
    ("tab:mutation", "Mutation evaluation of the phase linter."),
    ("tab:replication", "Expand/contract compared with replication-based migration."),
    ("tab:tcoinputs", "Inputs of the three-year cost model."),
    ("tab:tco", "Three-year cost, base case (USD)."),
    ("tab:threats", "Threats to validity and their mitigation."),
]
TABLE_INTRO = {  # for tables that follow a heading directly
    "tab:related": "Table~\\ref{tab:related} groups the related work by strand.",
    "tab:factors": "Table~\\ref{tab:factors} lists the factors and their levels.",
    "tab:measures": "Table~\\ref{tab:measures} defines the measures.",
    "tab:apparatus": "Table~\\ref{tab:apparatus} describes the apparatus.",
    "tab:failed": "Table~\\ref{tab:failed} gives the median failed requests per run in every cell.",
    "tab:tests": "Table~\\ref{tab:tests} summarises the confirmatory tests.",
    "tab:locks": "Table~\\ref{tab:locks} shows the lock behaviour of expand/contract under contention.",
    "tab:replication": "Table~\\ref{tab:replication} compares expand/contract with replication-based migration.",
    "tab:threats": "Table~\\ref{tab:threats} lists the threats to validity and how they were addressed.",
}
COLWIDTHS = {  # relative column widths per table (each list sums to its column count)
    "tab:rqs": [0.30, 1.75, 0.95],
    "tab:related": [0.75, 1.05, 1.20],
    "tab:phases": [0.75, 1.40, 1.35, 0.50],
    "tab:factors": [0.70, 0.90, 1.40],
    "tab:measures": [0.80, 0.50, 1.70],
    "tab:apparatus": [0.60, 1.15, 1.25],
    "tab:failed": [0.75, 0.75, 1.15, 1.05, 1.20, 1.10],
    "tab:tests": [1.15, 0.70, 0.80, 1.40, 0.95],
    "tab:locks": [1.60, 0.85, 0.80, 0.75],
    "tab:mutation": [2.20, 0.60, 0.55, 0.65, 1.00],
    "tab:replication": [0.85, 1.00, 1.15, 1.00],
    "tab:tcoinputs": [0.85, 1.45, 0.70],
    "tab:tco": [1.30, 0.80, 1.05, 1.00, 1.05, 0.80],
    "tab:threats": [0.45, 1.25, 1.30],
}
FIGURES = {  # number -> (file, label)
    "1": ("figures/fig1_phase_model.pdf", "fig:phases"),
    "2": ("figures/fig2_architecture.pdf", "fig:setup"),
    "3": ("figures/fig3_failed_requests.pdf", "fig:failed"),
    "4": ("figures/fig4_lock_timeline.pdf", "fig:timeline"),
    "5": ("figures/fig5_tco.pdf", "fig:tco"),
}

# Citations, longest patterns first. Parenthetical [..] groups are handled separately.
NARRATIVE = [
    ("Malhotra, Elsayed, Torres and Venkatraman (2024)", r"\citet{malhotra2024}"),
    ("de Jong, van Deursen and Cleve (2017)", r"\citet{dejong2017}"),
    ("Humble and Farley (2010); Forsgren, Humble and Kim (2018)", r"\citet{humble2010}; \citet{forsgren2018}"),
    ("Ambler and Sadalage (2006); Sato (2014), ParallelChange", r"\citet{ambler2006}; \citet{sato2014}, ParallelChange"),
    ("Jedlitschka and Pfahl (2005)", r"\citet{jedlitschka2005}"),
    ("Wohlin et al. (2012)", r"\citet{wohlin2012}"),
    ("Malhotra et al. (2024)", r"\citet{malhotra2024}"),
    ("de Jong et al. (2017)", r"\citet{dejong2017}"),
    ("Curino et al. (2008)", r"\citet{curino2008}"),
    ("van Kampen (2022)", r"\citet{vankampen2022}"),
    ("Dijkstra's (2021)", r"\citeauthor{dijkstra2021}'s \citeyearpar{dijkstra2021}"),
    ("Dijkstra (2021)", r"\citet{dijkstra2021}"),
    ("Richter (2021)", r"\citet{richter2021}"),
    ("Oracle Technology Global Price List (2026)", r"Oracle price list \citep{oracle2026price}"),
    ("Oracle cloud licensing policy", r"Oracle cloud licensing policy \citep{oracle2026cloud}"),
    ("AWS MSK pricing", r"AWS MSK pricing \citep{awsmsk2026}"),
    ("RDS price list, via Bytebase", r"RDS price list, via Bytebase \citep{bytebase2026}"),
    ("Liquibase Open Source 4.29.2 (Apache 2.0), in Docker", r"Liquibase Open Source 4.29.2 (Apache 2.0) \citep{liquibase}, in Docker"),
    ("k6 0.54, constant arrival rate", r"k6 0.54 \citep{k6}, constant arrival rate"),
]
PAREN = {
    "Sato 2014": "sato2014", "Ambler and Sadalage 2006": "ambler2006", "de Jong et al. 2017": "dejong2017",
    "Malhotra et al. 2024": "malhotra2024", "van Kampen 2022": "vankampen2022", "Hevner et al. 2004": "hevner2004",
    "Mann and Whitney 1947": "mann1947", "Holm 1979": "holm1979", "Cliff 1993": "cliff1993",
    "Vargha and Delaney 2000": "vargha2000", "Garousi et al. 2019": "garousi2019",
}
# Open to-do notes resolved during conversion.
RESOLVE = {
    "[Cite the PostgreSQL 16 and Oracle 23ai documentation for the exact lock levels.]":
        r"\citep{postgresql16,oracle23ai}.",
    "[a separate, non-registered evaluation]": "(not part of the pre-registration)",
    "[Next: apply the linter to the changelogs of open-source projects to estimate how often these defects occur in practice.]":
        "Future work will apply the linter to the changelogs of open-source projects to estimate how often these defects occur in practice.",
    "[Replace the effort assumptions with practitioner estimates from the evaluation interviews.]":
        "Practitioner estimates of these efforts, planned as future work, would replace the assumptions.",
    "[vary the client timeout]": "future work: vary the client timeout",
    "[extend with defects found in open-source changelogs]": "future work: defects found in open-source changelogs",
    "[Oracle replication; more change types; 1M and 10M rows; higher rates; a replicated or Multi-AZ database, as van Kampen (2022) tested]":
        "Future work: Oracle; more change types; 1M and 10M rows; higher rates; a replicated or Multi-AZ database, as van Kampen (2022) tested",
    "[Practitioner evaluation or an industrial case]": "Future work: practitioner evaluation or an industrial case",
    "Same [Oracle replication later]": "Same (Oracle: future work)",
}

UNI = {"δ": r"$\delta$", "α": r"$\alpha$", "×": r"$\times$", "−": r"$-$", "≤": r"$\le$", "≥": r"$\ge$",
       "≈": r"$\approx$", "→": r"$\rightarrow$", "⁻¹⁰": r"$^{-10}$", "·": r"\textperiodcentered{}",
       "–": "--", "—": "---", "’": "'", "‘": "`", "“": "``", "”": "''", "\u00a0": "~"}


def esc(s: str) -> str:
    s = (s.replace("\\", r"\textbackslash{}").replace("&", r"\&").replace("%", r"\%").replace("$", r"\$")
         .replace("#", r"\#").replace("_", r"\_").replace("{", r"\{").replace("}", r"\}")
         .replace("~", r"\textasciitilde{}").replace("^", r"\textasciicircum{}"))
    for k, v in UNI.items():
        s = s.replace(k, v)
    return s


def inline(par) -> str:
    out = []
    for t in par:
        if t.tag != "text":
            continue
        child = list(t)
        if child:
            c = child[0]
            txt = "".join(c.itertext())
            if c.tag == "bold":
                out.append(r"\textbf{" + esc(txt) + "}")
            elif c.tag == "italic":
                out.append(r"\emph{" + esc(txt) + "}")
            elif c.tag == "code":
                out.append(r"\texttt{" + esc(txt) + "}")
            else:
                out.append(esc(txt))
        else:
            out.append(esc(t.text or ""))
    return cite("".join(out))


def cite(s: str) -> str:
    for raw, tex in RESOLVE.items():
        s = s.replace(esc(raw), tex)
    for raw, tex in NARRATIVE:
        s = s.replace(esc(raw), tex)

    def paren(m):
        parts = [p.strip() for p in m.group(1).split(";")]
        keys = [PAREN.get(p) for p in parts]
        if all(keys):
            return r"\citep{" + ",".join(keys) + "}"
        return m.group(0)
    s = re.sub(r"\[([^\[\]]+?)\]", paren, s)
    s = re.sub(r"\(Garousi et al\. 2019\)", r"\\citep{garousi2019}", s)
    # remaining bracketed notes are open to-dos: show them in red
    # (numeric intervals such as [1, 1] are not notes)
    s = re.sub(r"\[([^\[\]]{3,}?)\]",
               lambda m: (r"\todo{[" + m.group(1) + "]}") if re.search(r"[A-Za-z]{3}", m.group(1)) else m.group(0), s)
    s = re.sub(r"Figure (\d)", lambda m: r"Fig.~\ref{" + FIGURES[m.group(1)][1] + "}" if m.group(1) in FIGURES else m.group(0), s)
    return s


def heading_text(par) -> str:
    return re.sub(r"^\d+(\.\d+)*\s+", "", "".join(par.itertext()).strip())


def table_tex(tbl, label: str, caption: str) -> str:
    rows = [r for r in tbl if r.tag == "row"]
    ncol = max(len([c for c in r if c.tag == "cell"]) for r in rows)
    lines = []
    for i, r in enumerate(rows):
        cells = [c for c in r if c.tag == "cell"]
        vals = []
        for c in cells:
            pars = [p for p in c if p.tag == "paragraph"]
            v = " ".join(inline(p) for p in pars)
            # narrow cells: allow breaks after "/" and after hyphens between letters
            v = re.sub(r"(?<=[A-Za-z])/(?=[A-Za-z])", r"/\\allowbreak{}", v)
            v = re.sub(r"(?<=[A-Za-z])-(?=[A-Za-z])", r"-\\allowbreak{}", v)
            vals.append(r"\textbf{" + v + "}" if c.get("header") == "true" and v else v)
        vals += [""] * (ncol - len(vals))
        lines.append(" & ".join(vals) + r" \\")
        if i == 0:
            lines.append(r"\midrule")
    widths = COLWIDTHS.get(label)
    if widths and len(widths) == ncol:   # relative widths; tabularx needs them to sum to ncol
        spec = "".join(f">{{\\hsize={w:.2f}\\hsize}}X" for w in widths)
    else:
        spec = "X" * ncol if ncol > 2 else "lX"
    size = "\\footnotesize" if ncol >= 5 else "\\small"
    return ("\\begin{table}[htbp]\n\\centering" + size + "\n\\caption{" + caption + "}\n\\label{" + label + "}\n"
            "\\begin{tabularx}{\\textwidth}{" + spec + "}\n\\toprule\n" + "\n".join(lines) +
            "\n\\bottomrule\n\\end{tabularx}\n\\end{table}\n")


def main(src: str, dst: str) -> None:
    root = ET.fromstring(open(src, encoding="utf-8").read())
    blocks = list(root)
    out: list[str] = []
    tables = iter(TABLE_CAPTIONS)
    section = None
    skip_until_section = True
    pending_caption = {}
    i = 0
    while i < len(blocks):
        b = blocks[i]
        lvl = b.get("heading")
        if b.tag == "paragraph" and lvl in ("2", "3"):
            title = heading_text(b)
            if lvl == "2":
                section = title
                if title in ("Abstract",):
                    skip_until_section = True
                    i += 1
                    continue
                if title in ("References", "Data availability"):
                    break
                skip_until_section = False
                star = "*" if title in ("Data availability",) else ""
                out.append(f"\n\\section{star}{{{esc(title)}}}\n")
            else:
                out.append(f"\n\\subsection{{{esc(title)}}}\n")
            i += 1
            continue
        if skip_until_section or (b.tag == "paragraph" and lvl == "1") or b.tag == "blockquote":
            if b.tag == "table" and skip_until_section is False:
                pass
            else:
                i += 1
                continue
        if b.tag == "paragraph":
            media = b.find("media")
            if media is not None:
                m = re.match(r"Figure (\d)", media.get("alt", ""))
                num = m.group(1) if m else "?"
                path, label = FIGURES.get(num, ("figures/missing.pdf", "fig:missing"))
                cap = ""
                if i + 1 < len(blocks) and "".join(blocks[i + 1].itertext()).startswith(f"Figure {num}."):
                    cap = inline(blocks[i + 1])
                    # drop the doc's own "Figure N." prefix (already turned into Fig.~\ref)
                    cap = re.sub(r"^\\emph\{(Figure \d|Fig\.~\\ref\{[^}]+\})\.\}\s*", "", cap)
                    i += 1
                if not any(f"\\ref{{{label}}}" in o for o in out[-6:]):
                    out[-1] = add_ref(out[-1], f"Fig.~\\ref{{{label}}}")
                out.append("\\begin{figure*}[htbp]\n\\centering\n\\includegraphics[width=\\textwidth]{" + path +
                           "}\n\\caption{" + cap + "}\n\\label{" + label + "}\n\\end{figure*}\n")
                i += 1
                continue
            out.append(inline(b) + "\n")
        elif b.tag == "list":
            env = "enumerate" if b.get("kind") == "ordered" else "itemize"
            items = []
            for li in b:
                pars = [p for p in li if p.tag == "paragraph"]
                items.append("  \\item " + " ".join(inline(p) for p in pars))
            out.append(f"\\begin{{{env}}}\n" + "\n".join(items) + f"\n\\end{{{env}}}\n")
        elif b.tag == "table":
            label, caption = next(tables)
            if out[-1].lstrip().startswith(("\\section", "\\subsection")):
                # table straight after a heading: introduce it with a sentence of its own
                out.append(TABLE_INTRO.get(label, f"Table~\\ref{{{label}}} summarises this section.") + "\n")
            else:
                out[-1] = add_ref(out[-1], f"Table~\\ref{{{label}}}")
            out.append(table_tex(b, label, caption))
        i += 1
    open(dst, "w", encoding="utf-8").write("\n".join(out))
    print(f"wrote {dst}: {sum(len(o.split()) for o in out)} words (approx., LaTeX included)")


def add_ref(par: str, ref: str) -> str:
    """Cite a table/figure in the paragraph that introduces it (before its final punctuation)."""
    if ref.split("{")[-1] in par:
        return par
    stripped = par.rstrip()
    if stripped.endswith("\\end{itemize}") or stripped.endswith("\\end{enumerate}") or stripped.endswith("\\end{table}") \
            or stripped.endswith("\\end{figure*}"):
        return par + f"\n{ref[0].upper() + ref[1:]} gives the details.\n" if not ref.startswith("Fig") else par + f"\nSee {ref}.\n"
    m = re.search(r"([.:;])\s*$", stripped)
    if m:
        return stripped[:m.start()] + f" ({ref})" + m.group(1) + "\n"
    return stripped + f" ({ref}).\n"


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
