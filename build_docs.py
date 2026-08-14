#!/usr/bin/env python3
"""Build Aplomb's PDF documentation.

    python3 build_docs.py --pdf

Markdown is the source of truth. Edit README.md or docs/*.md and re-run; never
edit the generated .tex, or the two diverge and the PDF stops matching the
repository.

The conversion machinery is deliberately copied from the av-guard handbook
builder rather than imported: that code was debugged against real content, and
two of its fixes are non-obvious. Verbatim blocks must be protected from the
unicode substitution table, because LaTeX does not interpret commands inside
them and the table would otherwise print literal "$\\rho$" in code listings.
And every verbatim line must stay under about 74 characters, because verbatim
does not wrap and long lines are silently truncated at the page edge --- which
once cost a formula its closing parenthesis.
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent

SUBS = [
    ("m/s\u00b3", r"\si{\metre\per\second\cubed}"),
    ("m/s\u00b2", r"\si{\metre\per\second\squared}"),
    ("m/s", r"\si{\metre\per\second}"),
    ("\u03bc", r"$\mu$"), ("\u03c1", r"$\rho$"),
    ("\u2264", r"$\leq$"), ("\u2265", r"$\geq$"), ("\u2261", r"$\equiv$"),
    ("\u00d7", r"$\times$"), ("\u00b7", r"$\cdot$"),
    ("\u2192", r"$\rightarrow$"), ("\u2212", r"$-$"),
    ("\u26a0", r"$\dagger$"), ("\u00b2", r"$^{2}$"), ("\u00b3", r"$^{3}$"),
    ("\u2248", r"$\approx$"), ("\u2208", r"$\in$"),
    ("\u00a7", r"\S"), ("\u00bd", r"$\tfrac{1}{2}$"),
    ("\u2014", "---"), ("\u2013", "--"),
    ("\u2018", "`"), ("\u2019", "'"), ("\u201c", "``"), ("\u201d", "''"),
    ("\u2502", "|"), ("\u251c", "|"), ("\u2514", "\\"), ("\u2500", "-"),
    ("\u2022", r"$\bullet$"),
]

VERB_SUBS = [
    ("\u03c1", "rho"), ("\u03bc", "mu"), ("\u00b2", "^2"), ("\u00b3", "^3"),
    ("\u2264", "<="), ("\u2265", ">="), ("\u2192", "->"), ("\u2212", "-"),
    ("\u00b7", "*"), ("\u2022", "*"), ("\u2014", "--"), ("\u2013", "-"),
    ("\u2018", "'"), ("\u2019", "'"), ("\u201c", '"'), ("\u201d", '"'),
    ("\u2502", "|"), ("\u251c", "|"), ("\u2514", "\\"), ("\u2500", "-"),
    ("\u00a7", "S"), ("\u2248", "~"),
]


def _protect_verbatim(s: str):
    """Split verbatim blocks out so substitutions cannot reach inside them."""
    parts, held, depth = [], [], 0
    for line in s.splitlines(keepends=True):
        st = line.strip()
        if st.startswith("\\begin{verbatim}") or st.startswith("\\begin{Verbatim}"):
            depth += 1
        if depth:
            held.append(line)
            if st.startswith("\\end{verbatim}") or st.startswith("\\end{Verbatim}"):
                depth -= 1
                if depth == 0:
                    parts.append(("verb", "".join(held)))
                    held = []
        else:
            parts.append(("text", line))
    if held:
        parts.append(("verb", "".join(held)))
    return parts


def latexify(s: str) -> str:
    out = []
    for kind, chunk in _protect_verbatim(s):
        for a, b in (VERB_SUBS if kind == "verb" else SUBS):
            chunk = chunk.replace(a, b)
        out.append(chunk)
    return "".join(out)


def pandoc(src: str) -> str:
    r = subprocess.run(
        ["pandoc", "-f", "markdown-auto_identifiers", "-t", "latex",
         "--top-level-division=section", "--wrap=preserve", "--no-highlight"],
        input=src, capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"pandoc failed:\n{r.stderr}")
    return r.stdout


PREAMBLE = r"""% RSS Conformance Suite documentation
%
% GENERATED FILE -- do not edit. Regenerate with: python3 build_docs.py --pdf
% Source of truth: README.md

\documentclass[11pt,a4paper]{article}
\usepackage[T1]{fontenc}
\usepackage[utf8]{inputenc}
\IfFileExists{libertine.sty}{%
  \usepackage[tabular,lining]{libertine}%
  \renewcommand{\sfdefault}{LinuxBiolinumT-TLF}%
  \IfFileExists{microtype.sty}{\usepackage{microtype}}{}%
}{\IfFileExists{lmodern.sty}{\usepackage{lmodern}}{}}

\usepackage[left=1.15in,right=1.3in,top=1.15in,bottom=1.15in]{geometry}
\usepackage{booktabs}
\usepackage{longtable}
\usepackage{array}
\usepackage{calc}
\usepackage{amsmath}
\usepackage{amssymb}
\usepackage{siunitx}
\sisetup{per-mode=symbol}
\usepackage[table]{xcolor}
\usepackage{enumitem}
\usepackage{fancyvrb}
\usepackage{titlesec}
\usepackage[most]{tcolorbox}
\usepackage{fancyhdr}
\usepackage{tikz}
\usetikzlibrary{arrows.meta,positioning,calc}

\definecolor{ink}{HTML}{1A1A1A}
\definecolor{accent}{HTML}{1F5673}
\definecolor{rule}{HTML}{C8D3DA}
\definecolor{wash}{HTML}{F4F7F9}
\definecolor{muted}{HTML}{5A6B75}
\definecolor{danger}{HTML}{B23A48}
\definecolor{safe}{HTML}{3F7D58}
\color{ink}

\usepackage[colorlinks=true,linkcolor=accent,urlcolor=accent]{hyperref}

\titleformat{\section}
  {\sffamily\bfseries\Large\color{accent}}{\thesection}{0.7em}{}
  [\vspace{-0.5em}\color{rule}\rule{\linewidth}{0.8pt}]
\titleformat{\subsection}
  {\sffamily\bfseries\large\color{ink}}{\thesubsection}{0.6em}{}
\titlespacing*{\section}{0pt}{1.8em}{0.8em}
\titlespacing*{\subsection}{0pt}{1.3em}{0.45em}

\pagestyle{fancy}\fancyhf{}
\renewcommand{\headrulewidth}{0pt}
\fancyfoot[C]{\sffamily\small\color{muted}\thepage}

\renewcommand{\arraystretch}{1.22}
\arrayrulecolor{rule}

\renewenvironment{quote}
  {\begin{tcolorbox}[enhanced, breakable, colback=wash, colframe=accent,
    boxrule=0pt, leftrule=2.5pt, arc=0pt, left=12pt, right=12pt,
    top=9pt, bottom=9pt, before skip=10pt, after skip=10pt]}
  {\end{tcolorbox}}

\providecommand{\tightlist}{\setlength{\itemsep}{2pt}\setlength{\parskip}{0pt}}
\providecommand{\passthrough}[1]{#1}
\providecommand{\phantomsection}{}

\setlength{\parskip}{0.55em}
\setlength{\parindent}{0pt}
\linespread{1.07}
\setlist[itemize]{leftmargin=1.3em, itemsep=3pt}

\begin{document}

\thispagestyle{empty}
\begin{center}
\vspace*{2.3cm}
{\color{rule}\rule{0.38\linewidth}{1.1pt}}
\vspace{1.0cm}

{\sffamily\bfseries\fontsize{30}{36}\selectfont\color{accent}
 Aplomb\par}
\vspace{0.7cm}
{\sffamily\large\color{ink}
 Does your safety monitor compute the distances it says it does?\par}
\vspace{0.5cm}
{\itshape\small\color{muted}
 From the French \emph{\`a plomb} --- ``to the plumb line''\par}

\vspace{1.0cm}
{\color{rule}\rule{0.38\linewidth}{1.1pt}}
\vspace{2.0cm}

\begin{minipage}{0.86\linewidth}\centering\small\color{muted}
7{,}180 test vectors \quad\textbullet\quad expectations from an independent
implementation\\[3pt]
7 documented divergence classes \quad\textbullet\quad 37 tests of the tool itself
\end{minipage}

\vspace{1.6cm}
\begin{center}
\begin{tikzpicture}[font=\sffamily\small,
  box/.style={draw=rule, rounded corners=2pt, minimum height=1.15cm,
              text width=2.7cm, align=center, fill=white}]
\node[box, fill=wash] (a) at (0,0) {\textbf{7,180}\\{\scriptsize vectors}};
\node[box] (b) at (3.6,0) {\textbf{your}\\{\scriptsize implementation}};
\node[box, draw=accent, line width=1pt] (c) at (7.2,0)
  {\textbf{report}\\{\scriptsize by direction}};
\draw[-{Stealth[length=2.5mm]}, accent, line width=0.8pt] (a) -- (b);
\draw[-{Stealth[length=2.5mm]}, accent, line width=0.8pt] (b) -- (c);
\end{tikzpicture}
\end{center}

\vfill
{\sffamily\color{muted} \today\par}
\vspace{1.2cm}
\end{center}
\newpage

\thispagestyle{empty}
{\hypersetup{linkcolor=ink}\setcounter{tocdepth}{2}\tableofcontents}
\newpage

"""


def build(make_pdf: bool) -> int:
    if not shutil.which("pandoc"):
        sys.exit("pandoc not found")

    md = (ROOT / "README.md").read_text()
    body = md[md.index("## The problem this solves"):]
    body = re.sub(r"^##(#*) ", r"#\1 ", body, flags=re.M)

    tex = latexify(pandoc(body))
    tex = re.sub(r"\\begin\{center\}\\rule.*?\\end\{center\}\n?", "", tex)
    tex = tex.replace(r"\textasciitilde", r"$\sim$")

    out = ROOT / "docs" / "aplomb.tex"
    out.parent.mkdir(exist_ok=True)
    out.write_text(PREAMBLE + tex + "\n\\end{document}\n")

    stray = sorted({c for c in out.read_text() if ord(c) > 127})
    print(f"wrote {out.name} ({out.stat().st_size} chars)")
    if stray:
        print(f"  WARNING: non-ASCII survived: {stray}")

    # Verbatim lines are silently truncated at the page edge if too long.
    over = [l for b in re.findall(r"\\begin\{verbatim\}(.*?)\\end\{verbatim\}",
                                  out.read_text(), re.S)
            for l in b.splitlines() if len(l) > 74]
    if over:
        print(f"  WARNING: {len(over)} verbatim lines over 74 chars "
              f"(will be truncated):")
        for l in over[:5]:
            print(f"    {len(l):>3}  {l[:70]}")

    if make_pdf:
        if not shutil.which("pdflatex"):
            sys.exit("pdflatex not found; use Overleaf")
        for i in (1, 2, 3):
            r = subprocess.run(["pdflatex", "-interaction=nonstopmode",
                                out.name], cwd=out.parent, capture_output=True)
            errs = [l for l in r.stdout.decode("utf-8", "replace").splitlines()
                    if l.startswith("! ")]
            if errs and i == 3:
                for e in errs[:8]:
                    print("   ", e)
                return 1
        print("wrote docs/aplomb.pdf")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--pdf", action="store_true")
    raise SystemExit(build(ap.parse_args().pdf))
