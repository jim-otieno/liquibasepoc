#!/usr/bin/env python3
"""Static checks for the JSS LaTeX package (no LaTeX installation needed).

    python paper/jss/check_tex.py

Citations vs refs.bib, \\ref vs \\label, balanced environments and braces,
abstract word count (limit 250), highlight lengths (limit 85), open to-dos.
"""
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
main = (HERE / "main.tex").read_text(encoding="utf-8")
body = (HERE / "body.tex").read_text(encoding="utf-8")
bib = (HERE / "refs.bib").read_text(encoding="utf-8")
tex = main + body
ok = True

keys = set(re.findall(r"@\w+\{([^,]+),", bib))
cited = {k.strip() for g in re.findall(r"\\cite\w*\{([^}]+)\}", tex) for k in g.split(",")}
for name, s in (("cited but not in refs.bib", cited - keys), ("in refs.bib but never cited", keys - cited)):
    print(f"{name}: {sorted(s) or 'none'}")
    ok &= not s

labels = set(re.findall(r"\\label\{([^}]+)\}", tex))
refs = set(re.findall(r"\\ref\{([^}]+)\}", tex))
print("refs without a label:", sorted(refs - labels) or "none")
print("labels never referenced:", sorted(labels - refs) or "none")
ok &= not (refs - labels) and not (labels - refs)

for env in ["table", "figure*", "tabularx", "itemize", "enumerate", "abstract", "frontmatter", "keyword", "document"]:
    b = len(re.findall(r"\\begin\{" + re.escape(env) + r"\}", tex))
    e = len(re.findall(r"\\end\{" + re.escape(env) + r"\}", tex))
    if b != e:
        print("UNBALANCED environment", env, b, e)
        ok = False

depth = low = 0
for ch in re.sub(r"\\[{}]", "", re.sub(r"(?<!\\)%.*", "", tex)):
    depth += ch == "{"
    depth -= ch == "}"
    low = min(low, depth)
print("brace balance:", depth, "(lowest", low, ")")
ok &= depth == 0 and low == 0

ab = re.search(r"\\begin\{abstract\}(.*?)\\end\{abstract\}", main, re.S).group(1)
ab = re.sub(r"\\textbf\{([^}]*)\}", r"\1", ab)
ab = re.sub(r"\$[^$]*\$", "x", ab).replace("\\,", " ")
n = len(ab.split())
print("abstract words:", n, "(limit 250)")
ok &= n <= 250

for line in (HERE / "highlights.txt").read_text(encoding="utf-8").splitlines():
    if line.startswith("- "):
        h = line[2:]
        flag = "" if len(h) <= 85 else "  TOO LONG"
        print(f"highlight {len(h):>3} chars{flag}: {h}")
        ok &= len(h) <= 85

text_only = re.sub(r"\\begin\{(table|figure\*)\}.*?\\end\{\1\}", " ", body, flags=re.S)
words = len(re.sub(r"\\[a-zA-Z]+\*?(\[[^\]]*\])?(\{[^}]*\})?", " ", text_only).split())
print("body words outside tables and figures (approx.):", words)
todos = re.findall(r"\\todo\{(\[[^]]*\])\}", tex)
print(f"open to-dos ({len(todos)}):")
for t in todos:
    print("  ", t[:110])
print("STATIC CHECKS:", "PASS" if ok else "FAIL")
