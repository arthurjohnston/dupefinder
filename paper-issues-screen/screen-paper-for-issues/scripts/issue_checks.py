#!/usr/bin/env python3
"""Offline mechanical checks on one paper: places where its numbers or wording look wrong.

Everything printed is a place to look, not a finding. Each line gives the page and a short quote. Read the
passage before you count it: a one-tailed test, an adjusted p-value, a typo in the statistic rather than
the p-value, a percentage of a different denominator, all look like errors here and aren't misconduct.

Checks (`scan`, the default):
  stats        recomputes the p-value of every t(df)=, F(d1,d2)=, chi2(df)=, r(df)= and z= test reported
               with its p, allowing for the statistic's printed rounding (statcheck's rule). `gross` means
               the reported p and the recomputed one sit on opposite sides of .05.
  percent      "k/n (p%)" and "k of n (p%)" where p is not k/n under rounding or truncation; and
               "k (p%)" / "p%" with p over 100 inside a count.
  pvalues      "p = .000" (software output copied as printed; means p < .001). A care signal only.
  tortured     tortured phrases (a paraphrasing tool's synonym swaps: "counterfeit consciousness" for
               artificial intelligence). A built-in list of well-known ones; --phrases FILE adds the
               Problematic Paper Screener's CSV (columns "Fingerprint - Tortured Phrase","Expected Text").
  llm          text a chatbot leaves behind ("As an AI language model", "Regenerate response",
               "as of my last knowledge update", "[insert ...]").
  references   reference-list years after the paper's own (--year), and DOIs printed twice with
               different reference numbers. The reference DOIs are written out with --dois FILE for
               lookup_checks.py.

Hand helpers, for what you find while reading (in the blind test, recomputing from the paper's own
tables by hand found more than every automatic check together):
  grim MEAN N [--items K]          can a mean of N integer responses (K items each) print as MEAN?
  pcheck TEST STAT DF [DF2] --p P  recompute one p-value (TEST: t, F, chi2, r, z). For a correlation
                                   from n pairs, df = n - 2.
  table "a,b/c,d" [--p P]          chi-square (with Yates for 2x2), Fisher exact (2x2) and phi/Cramer's
                                   V from a table of counts, rows separated by "/"
  tsum M1 SD1 N1 M2 SD2 N2 [--sem] [--p P]   t-test from summary statistics, pooled and Welch
  sdmax MEAN N [--lo 0] [--hi H]   the largest SD that N values within [lo, hi] with this mean can have
  regt COEF SE [--df DF] [--p P]   t (or z) and p for a regression coefficient and its standard error

  python3 -I issue_checks.py paper.pdf|paper.txt [--year 2021] [--phrases pps_tortured.csv] [--dois refs.txt]
  python3 -I issue_checks.py grim 3.47 17
  python3 -I issue_checks.py pcheck t 2.20 28 --p .036
  python3 -I issue_checks.py table "12,25/3,30" --p "<.01"
  python3 -I issue_checks.py tsum 83 7.3 10 118 12.2 12 --sem
  python3 -I issue_checks.py sdmax 1.50 7

Standard library only, plus pdftotext. The PDF is only ever passed to pdftotext.
"""
import argparse
import csv
import math
import re
import subprocess
import sys
import unicodedata
from collections import defaultdict

# ---------------------------------------------------------------- distributions (stdlib only)


def _betacf(a, b, x):
    """Continued fraction for the regularized incomplete beta (Numerical Recipes 6.4)."""
    tiny = 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    d = 1.0 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 400):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c
        c = c if abs(c) > tiny else tiny
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c
        c = c if abs(c) > tiny else tiny
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 3e-14:
            break
    return h


def betainc(a, b, x):
    """Regularized incomplete beta I_x(a, b)."""
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    lbt = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1 - x)
    if x < (a + 1) / (a + b + 2):
        return math.exp(lbt) * _betacf(a, b, x) / a
    return 1.0 - math.exp(lbt) * _betacf(b, a, 1 - x) / b


def gammaincc(a, x):
    """Regularized upper incomplete gamma Q(a, x)."""
    if x <= 0:
        return 1.0
    if x < a + 1:
        s, term, n = 1.0 / a, 1.0 / a, a
        for _ in range(1000):
            n += 1
            term *= x / n
            s += term
            if abs(term) < abs(s) * 1e-15:
                break
        return 1.0 - s * math.exp(-x + a * math.log(x) - math.lgamma(a))
    tiny = 1e-300
    b = x + 1 - a
    c, d = 1 / tiny, 1 / b
    h = d
    for i in range(1, 1000):
        an = -i * (i - a)
        b += 2
        d = an * d + b
        d = 1 / (d if abs(d) > tiny else tiny)
        c = b + an / c
        c = c if abs(c) > tiny else tiny
        delta = d * c
        h *= delta
        if abs(delta - 1) < 1e-15:
            break
    return math.exp(-x + a * math.log(x) - math.lgamma(a)) * h


def p_value(test, stat, df1=None, df2=None):
    """Two-tailed p for t, r and z; upper tail for F and chi2."""
    stat = abs(stat)
    if test == "z":
        return math.erfc(stat / math.sqrt(2))
    if test == "t":
        return betainc(df1 / 2, 0.5, df1 / (df1 + stat * stat))
    if test == "r":
        if stat >= 1:
            return 0.0
        t = stat * math.sqrt(df1 / (1 - stat * stat))
        return betainc(df1 / 2, 0.5, df1 / (df1 + t * t))
    if test == "F":
        return betainc(df2 / 2, df1 / 2, df2 / (df2 + df1 * stat))
    if test == "chi2":
        return gammaincc(df1 / 2, stat / 2)
    raise ValueError(test)


def decimals(s):
    s = s.lstrip("-")
    return len(s.split(".")[1]) if "." in s else 0


def p_range(test, stat_s, df1, df2):
    """The p-values a statistic printed as stat_s can give, allowing for its rounding."""
    st = abs(float(stat_s))
    half = 0.5 * 10 ** -decimals(stat_s)
    lo_s, hi_s = max(st - half, 0.0), st + half
    if test == "r":
        hi_s = min(hi_s, 0.999999)
    a, b = p_value(test, lo_s, df1, df2), p_value(test, hi_s, df1, df2)
    return min(a, b), max(a, b), p_value(test, st, df1, df2)


def consistent(rel, p_rep, p_rep_s, lo, hi):
    """Can a p in [lo, hi] be printed as `p rel p_rep`?"""
    if rel in ("<", "≤"):
        return lo < p_rep or (rel == "≤" and lo <= p_rep)
    if rel in (">", "≥"):
        return hi > p_rep
    half = 0.5 * 10 ** -decimals(p_rep_s)
    # rounding, or truncation (some software truncates)
    return (lo <= p_rep + half and hi >= p_rep - half) or (lo <= p_rep + 2 * half and hi >= p_rep)


# ---------------------------------------------------------------- text

NUM = r"(-?\d*\.?\d+)"
P_PART = r"[,;]?\s*(?:two[- ]tailed\s*)?,?\s*p\s*([<>=≤≥])\s*(\d*\.?\d+(?:\s*[x×]\s*10\s*-\s*\d+|[eE]-\d+)?)"
TESTS = [
    ("t", re.compile(r"\bt\s*\(\s*(\d+(?:\.\d+)?)\s*\)\s*=\s*" + NUM + P_PART)),
    ("F", re.compile(r"\bF\s*\(\s*(\d+(?:\.\d+)?)\s*[,;/]\s*(\d+(?:\.\d+)?)\s*\)\s*=\s*" + NUM + P_PART)),
    ("chi2", re.compile(r"(?:χ|chi|Χ|X)\s*(?:2|²|-square[d]?|\^2)?\s*\(\s*(\d+)(?:\s*,\s*[Nn]\s*=\s*\d+)?\s*\)"
                        r"\s*=\s*" + NUM + P_PART)),
    ("r", re.compile(r"\br\s*\(\s*(\d+)\s*\)\s*=\s*" + NUM + P_PART)),
    ("z", re.compile(r"(?<![\w.])[zZ]\s*=\s*" + NUM + P_PART)),
]
EPS = re.compile(r"(?:ε|epsilon|GG|HF)\s*[=:]\s*(0?\.\d+)", re.I)
PCT_FRAC = re.compile(r"\b(\d{1,6})\s*(?:/|out of|of)\s*(\d{1,6})\s*\(\s*(\d{1,3}(?:\.\d+)?)\s*%")
PCT_OVER = re.compile(r"\b(\d{1,6})\s*\(\s*(\d{3,}(?:\.\d+)?)\s*%\s*\)")
ZERO_P = re.compile(r"(?<![\w.])[pP]\s*(?:-?value)?\s*=\s*0?\.000?\b(?!\d)")

LLM = re.compile(
    r"as an AI language model|as an AI model|I(?:'| a)m (?:just )?an AI\b|regenerate response"
    r"|as of my (?:last )?knowledge (?:update|cutoff|cut-off)|my knowledge cutoff"
    r"|I (?:cannot|can't|am unable to) (?:browse|access real-time|provide real-time)"
    r"|\[insert [^\]]{1,40}\]|\[(?:your|author|journal) name\]|certainly[,!] here (?:is|are)\b"
    r"|here is (?:a|the) (?:revised|rewritten|paraphrased) version|I hope this helps"
    r"|as a large language model|ChatGPT said:|Copy code\s*$",
    re.I | re.M)

# Well-known tortured phrases (Cabanac, Labbé & Magazinov 2021 and the Problematic Paper Screener).
# Each fires only as a whole phrase. Pass --phrases for the full list.
TORTURED = {
    "counterfeit consciousness": "artificial intelligence",
    "man-made consciousness": "artificial intelligence",
    "man-made brainpower": "artificial intelligence",
    "profound learning": "deep learning",
    "profound neural": "deep neural",
    "colossal information": "big data",
    "huge information": "big data",
    "enormous information": "big data",
    "irregular woodland": "random forest",
    "arbitrary woodland": "random forest",
    "irregular backwoods": "random forest",
    "choice tree": "decision tree",
    "bolster vector machine": "support vector machine",
    "backing vector machine": "support vector machine",
    "fake neural": "artificial neural",
    "counterfeit neural": "artificial neural",
    "neural organization": "neural network",
    "neural organizations": "neural networks",
    "flag to commotion": "signal to noise",
    "sign to commotion": "signal to noise",
    "bosom malignancy": "breast cancer",
    "bosom disease": "breast cancer",
    "kidney disappointment": "kidney failure",
    "renal disappointment": "renal failure",
    "lactose bigotry": "lactose intolerance",
    "parcel misfortune": "packet loss",
    "mean square blunder": "mean square error",
    "mean squared blunder": "mean squared error",
    "root mean square blunder": "root mean square error",
    "straight relapse": "linear regression",
    "strategic relapse": "logistic regression",
    "calculated relapse": "logistic regression",
    "subterranean insect state": "ant colony",
    "subterranean insect settlement": "ant colony",
    "cloud figuring": "cloud computing",
    "distributed computing climate": "cloud computing environment",
    "remote sensor organization": "wireless sensor network",
    "remote sensor arrange": "wireless sensor network",
    "versatile organization": "mobile network",
    "irregular access memory": "random access memory",
    "arbitrary access memory": "random access memory",
    "vitality utilization": "energy consumption",
    "vitality proficiency": "energy efficiency",
    "haphazard backwoods": "random forest",
    "k-closest neighbor": "k-nearest neighbor",
    "k-closest neighbour": "k-nearest neighbour",
    "convolutional neural organization": "convolutional neural network",
    "picture handling": "image processing",
    "picture acknowledgment": "image recognition",
    "discourse acknowledgment": "speech recognition",
    "regular language preparing": "natural language processing",
    "normal language handling": "natural language processing",
    "information mining procedures": "data mining techniques",
    "web of things": "internet of things",
    "savvy city": "smart city",
    "shrewd city": "smart city",
    "acknowledgment rate": "recognition rate",
    "exactness rate": "accuracy rate",
    "preparing information": "training data",
    "preparation information": "training data",
    "test information": "test data",
    "highlight extraction": "feature extraction",
    "trademark extraction": "feature extraction",
    "worldwide warming": "global warming",
    "ozone harming substance": "greenhouse gas",
    "nursery gas": "greenhouse gas",
    "circulatory strain": "blood pressure",
    "pulse level": "blood pressure level",
    "malignant growth": "cancer",
    "coronary illness": "heart disease",
    "lung malignant growth": "lung cancer",
    "bosom malignant growth": "breast cancer",
    "liver malignant growth": "liver cancer",
}
# Phrases from the list above that also occur in ordinary prose; they count only alongside others.
TORTURED_WEAK = {"test information", "malignant growth", "circulatory strain", "pulse level", "web of things",
                 "coronary illness", "choice tree", "worldwide warming", "exactness rate",
                 "preparing information"}

REFS_HEAD = re.compile(r"^\s*(?:\d+\.?\s*)?(?:references|bibliography|works cited|literature cited|"
                       r"refer[eê]ncias(?: bibliogr[aá]ficas)?|referencias|bibliograf[ií]a|"
                       r"literatur(?:verzeichnis)?|bibliographie)\s*:?\s*$", re.I | re.M)
DOI = re.compile(r"\b(10\.\d{4,9}/[^\s\"<>]+)", re.I)


def norm(t):
    t = unicodedata.normalize("NFKC", t)
    return (t.replace("−", "-").replace("–", "-").replace(" ", " ").replace(" ", " ")
            .replace("ﬁ", "fi").replace("ﬂ", "fl"))


def page_of(text, pos):
    return text.count("\f", 0, pos) + 1


def quote(text, pos, width=90):
    s = text[max(0, pos - 20): pos + width].replace("\n", " ").replace("\f", " ")
    return re.sub(r"\s+", " ", s).strip()


def fmt(p):
    return f"{p:.3g}" if p >= 0.001 else f"{p:.1e}"


def parse_p(s):
    s = s.replace(" ", "")
    m = re.match(r"(\d*\.?\d+)[x×]10-(\d+)$", s)
    if m:
        return float(m.group(1)) * 10 ** -int(m.group(2))
    return float(s)


def check_stats(text, hits):
    n = 0
    for test, rx in TESTS:
        for m in rx.finditer(text):
            g = m.groups()
            if test == "F":
                df1, df2, stat_s, rel, p_s = float(g[0]), float(g[1]), g[2], g[3], g[4]
            else:
                df1, df2, stat_s, rel, p_s = (float(g[0]) if test != "z" else None), None, g[-3], g[-2], g[-1]
                if test == "z":
                    stat_s, rel, p_s = g[0], g[1], g[2]
            try:
                p_rep = parse_p(p_s)
                if (df1 is not None and df1 <= 0) or (df2 is not None and df2 <= 0):
                    continue
                if p_rep > 1:
                    hits["stats"].append((page_of(text, m.start()), f"p = {p_s} is above 1: " + quote(text, m.start())))
                    continue
                if test == "r" and abs(float(stat_s)) > 1:
                    hits["stats"].append((page_of(text, m.start()), f"r = {stat_s} is outside [-1, 1]: "
                                          + quote(text, m.start())))
                    continue
                lo, hi, mid = p_range(test, stat_s, df1, df2)
            except (ValueError, OverflowError, ZeroDivisionError):
                continue
            n += 1
            if consistent(rel, p_rep, p_s, lo, hi):
                continue
            # Greenhouse-Geisser / Huynh-Feldt: df multiplied by a printed epsilon
            eps = EPS.search(text, m.end(), m.end() + 60)
            note = ""
            if eps and test == "F":
                e = float(eps.group(1))
                if 0 < e <= 1:
                    lo, hi, mid = p_range(test, stat_s, df1 * e, df2 * e)
                    if consistent(rel, p_rep, p_s, lo, hi):
                        continue
                    note = f" (df x epsilon {e})"
            gross = (p_rep < 0.05 or (rel in "<≤" and p_rep <= 0.05)) != (mid < 0.05)
            hits["stats"].append((page_of(text, m.start()),
                                  f"{'GROSS ' if gross else ''}reported p {rel} {p_s}, recomputed {fmt(mid)} "
                                  f"(range {fmt(lo)}-{fmt(hi)}){note}: " + quote(text, m.start())))
    return n


def check_percent(text, hits):
    n_checked = 0
    for m in PCT_FRAC.finditer(text):
        k, n, p_s = int(m.group(1)), int(m.group(2)), m.group(3)
        if n == 0 or k > n or n < 2 or (1900 <= n <= 2100):
            continue
        n_checked += 1
        true = 100 * k / n
        d = decimals(p_s)
        p = float(p_s)
        half = 0.5 * 10 ** -d
        if abs(true - p) <= half + 1e-9 or 0 <= true - p < 2 * half:
            continue
        # 100 - p: the percentage of the complement, a common harmless slip of wording, still worth a look
        hits["percent"].append((page_of(text, m.start()),
                                f"{k}/{n} is {true:.{max(d, 1)}f}%, printed {p_s}%: " + quote(text, m.start())))
    for m in PCT_OVER.finditer(text):
        if float(m.group(2)) > 100:
            hits["percent"].append((page_of(text, m.start()), f"count with {m.group(2)}%: " + quote(text, m.start())))
    return n_checked


def check_pvalues(text, hits):
    """p = .000 is SPSS output copied as printed: a reporting slip (should be p < .001), never misconduct
    by itself. Listed once with a count, since it says how carefully the numbers were handled."""
    found = list(ZERO_P.finditer(text))
    if found:
        hits["pvalues"].append((page_of(text, found[0].start()), f"p = .000 printed {len(found)}x (means p < .001): "
                                + quote(text, found[0].start())))


def load_phrases(path):
    out = {}
    with open(path, newline="", encoding="utf-8", errors="replace") as f:
        for row in csv.DictReader(f):
            fp = row.get("Fingerprint - Tortured Phrase") or ""
            parts = re.findall(r'"([^"]+)"', fp) or [fp]
            if len(parts) != 1:  # 'X AND Y' fingerprints need context this check can't judge
                continue
            ph = parts[0].strip().lower()
            if len(ph.split()) >= 2:
                out[ph] = (row.get("Expected Text") or "").strip()
    return out


def check_tortured(text, hits, extra):
    flat = re.sub(r"-\s*\n\s*", "", text)
    flat = re.sub(r"\s+", " ", flat.lower())
    phrases = dict(TORTURED)
    phrases.update(extra)
    found = defaultdict(list)
    for ph, exp in phrases.items():
        for m in re.finditer(r"(?<![a-z])" + re.escape(ph) + r"(?![a-z])", flat):
            found[ph].append(m.start())
    strong = [ph for ph in found if ph not in TORTURED_WEAK]
    for ph, pos in sorted(found.items(), key=lambda kv: -len(kv[1])):
        exp = phrases[ph]
        hits["tortured"].append(("-", f"'{ph}' (for '{exp}') x{len(pos)}"
                                 f"{' [also ordinary prose]' if ph in TORTURED_WEAK else ''}: "
                                 + flat[max(0, pos[0] - 30): pos[0] + 70]))
    return len(found), len(strong)


def split_refs(text):
    heads = [m for m in REFS_HEAD.finditer(text) if m.start() > len(text) * 0.4]
    split = heads[-1].start() if heads else len(text)
    return text[:split], text[split:]


def check_references(text, refs, year, hits, dois_out):
    dois = []
    for m in DOI.finditer(refs.replace("\n", " ")):
        d = m.group(1).rstrip(".,;)]").lower()
        dois.append(d)
    if year:
        for m in re.finditer(r"(?<![\d/.-])((?:19|20)\d\d)[a-z]?(?![\d/])", refs):
            y = int(m.group(1))
            # year + 1 is routine (online-first, "in press" works dated on print); +2 or more is not
            if year + 2 <= y <= year + 15:
                ctx = refs[max(0, m.start() - 60): m.end() + 20]
                hits["references"].append(("refs", f"dated {y} in a {year} paper: "
                                           + re.sub(r"\s+", " ", ctx).strip()))
    seen = set()
    uniq = [d for d in dois if not (d in seen or seen.add(d))]
    if dois_out:
        with open(dois_out, "w") as f:
            f.write("\n".join(uniq) + ("\n" if uniq else ""))
    return len(uniq)


def scan(args):
    if args.pdf.lower().endswith(".txt"):
        text = norm(open(args.pdf, encoding="utf-8", errors="replace").read())
    else:
        out = subprocess.run(["pdftotext", "-q", args.pdf, "-"], capture_output=True, text=True, timeout=180)
        text = norm(out.stdout)
    if not text.strip():
        sys.exit("no text layer")
    body, refs = split_refs(text)
    hits = defaultdict(list)
    n_tests = check_stats(body, hits)
    n_pct = check_percent(body, hits)
    check_pvalues(body, hits)
    extra = load_phrases(args.phrases) if args.phrases else {}
    n_tort, n_strong = check_tortured(body, hits, extra)
    for m in LLM.finditer(text):
        hits["llm"].append((page_of(text, m.start()), quote(text, m.start())))
    n_dois = check_references(text, refs, args.year, hits, args.dois)

    words = len(body.split())
    print(f"{args.pdf}: {words} body words, {len(refs.split())} reference words, "
          f"{n_tests} tests with p checked, {n_pct} k/n (p%) checked, {n_dois} reference DOIs"
          + (f" (written to {args.dois})" if args.dois else ""))
    print(f"tortured phrases: {n_tort} distinct ({n_strong} not also ordinary prose)")
    order = ["llm", "stats", "percent", "pvalues", "tortured", "references"]
    if not any(hits.values()):
        print("nothing found")
    for k in order:
        if hits[k]:
            print(f"\n== {k} ({len(hits[k])})")
            for pg, msg in hits[k][:args.max]:
                print(f"  p.{pg}  {msg}")
            if len(hits[k]) > args.max:
                print(f"  ... {len(hits[k]) - args.max} more")


def grim(args):
    n, k = args.n, args.items
    d = decimals(args.mean)
    m = float(args.mean)
    total = n * k
    lo, hi = math.floor((m - 0.5 * 10 ** -d) * total), math.ceil((m + 0.5 * 10 ** -d) * total)
    ok = [s for s in range(lo, hi + 1) if abs(s / total - m) <= 0.5 * 10 ** -d + 1e-12]
    if ok:
        print(f"consistent: {ok[0]}/{total} = {ok[0] / total:.{d + 2}f}")
    else:
        near = sorted(range(lo, hi + 1), key=lambda s: abs(s / total - m))[:2]
        print(f"INCONSISTENT: no integer sum over {total} rounds to {args.mean}; nearest "
              + ", ".join(f"{s}/{total} = {s / total:.{d + 2}f}" for s in near))
    if total > 10 ** d:
        print(f"  (weak test: with N x items = {total} > {10 ** d}, almost any mean at {d} decimals passes)")


def pcheck(args):
    df1 = args.df[0] if args.df else None
    df2 = args.df[1] if len(args.df) > 1 else None
    lo, hi, mid = p_range(args.test, args.stat, df1, df2)
    print(f"{args.test}({', '.join(str(x) for x in args.df)}) = {args.stat}: p = {fmt(mid)} "
          f"(range {fmt(lo)}-{fmt(hi)} for the printed rounding)")
    if args.p:
        rel, ps = (args.p[0], args.p[1:]) if args.p[0] in "<>=" else ("=", args.p)
        ok = consistent(rel, float(ps), ps, lo, hi)
        print(f"reported p {rel} {ps}: {'consistent' if ok else 'INCONSISTENT'}"
              + ("" if ok else "; one-tailed would be " + fmt(mid / 2) if args.test in "tzr" else ""))


def report_p(p, given):
    if not given:
        return ""
    rel, ps = (given[0], given[1:]) if given[0] in "<>=" else ("=", given)
    pr = float(ps)
    ok = consistent(rel, pr, ps, p, p)
    return f"   reported p {rel} {ps}: {'consistent' if ok else 'INCONSISTENT'}"


def table(args):
    rows = [[float(x) for x in r.split(",")] for r in args.counts.split("/")]
    R, C = len(rows), len(rows[0])
    if any(len(r) != C for r in rows) or R < 2 or C < 2:
        sys.exit("rows must have the same number of cells, at least 2x2")
    n = sum(map(sum, rows))
    rs, cs = [sum(r) for r in rows], [sum(rows[i][j] for i in range(R)) for j in range(C)]
    chi = yates = 0.0
    for i in range(R):
        for j in range(C):
            e = rs[i] * cs[j] / n
            if e == 0:
                continue
            chi += (rows[i][j] - e) ** 2 / e
            yates += (max(0.0, abs(rows[i][j] - e) - 0.5)) ** 2 / e
    df = (R - 1) * (C - 1)
    p = gammaincc(df / 2, chi / 2)
    v = math.sqrt(chi / (n * (min(R, C) - 1)))
    print(f"n = {n:g}, row totals {[round(x) for x in rs]}, column totals {[round(x) for x in cs]}")
    print(f"chi2({df}) = {chi:.3f}, p = {fmt(p)}{report_p(p, args.p)}")
    if R == C == 2:
        py = gammaincc(0.5, yates / 2)
        (a, b), (c, d) = rows
        phi = (a * d - b * c) / math.sqrt(rs[0] * rs[1] * cs[0] * cs[1]) if all(rs + cs) else float("nan")
        print(f"Yates-corrected chi2(1) = {yates:.3f}, p = {fmt(py)}{report_p(py, args.p)}")
        a, b, c, d = map(int, (a, b, c, d))
        r1, c1, N = a + b, a + c, a + b + c + d

        def lp(x):
            return (math.lgamma(r1 + 1) + math.lgamma(N - r1 + 1) + math.lgamma(c1 + 1) + math.lgamma(N - c1 + 1)
                    - math.lgamma(N + 1) - math.lgamma(x + 1) - math.lgamma(r1 - x + 1)
                    - math.lgamma(c1 - x + 1) - math.lgamma(N - r1 - c1 + x + 1))
        obs = lp(a)
        pf = sum(math.exp(lp(x)) for x in range(max(0, r1 + c1 - N), min(r1, c1) + 1) if lp(x) <= obs + 1e-7)
        print(f"Fisher exact (two-sided) p = {fmt(min(pf, 1.0))}{report_p(min(pf, 1.0), args.p)}")
        print(f"phi = {phi:.3f}")
    else:
        print(f"Cramer's V = {v:.3f}")


def tsum(args):
    m1, s1, n1, m2, s2, n2 = args.m1, args.s1, args.n1, args.m2, args.s2, args.n2
    if args.sem:
        s1, s2 = s1 * math.sqrt(n1), s2 * math.sqrt(n2)
    sp = math.sqrt(((n1 - 1) * s1 ** 2 + (n2 - 1) * s2 ** 2) / (n1 + n2 - 2))
    t = (m1 - m2) / (sp * math.sqrt(1 / n1 + 1 / n2))
    df = n1 + n2 - 2
    p = p_value("t", t, df)
    print(f"SDs used: {s1:.3g}, {s2:.3g}" + (" (from SEM x sqrt n)" if args.sem else ""))
    print(f"pooled t({df:g}) = {t:.3f}, p = {fmt(p)}{report_p(p, args.p)}")
    v1, v2 = s1 ** 2 / n1, s2 ** 2 / n2
    tw = (m1 - m2) / math.sqrt(v1 + v2)
    dfw = (v1 + v2) ** 2 / (v1 ** 2 / (n1 - 1) + v2 ** 2 / (n2 - 1))
    pw = p_value("t", tw, dfw)
    print(f"Welch t({dfw:.1f}) = {tw:.3f}, p = {fmt(pw)}{report_p(pw, args.p)}")


def sdmax(args):
    m, n, lo = args.mean, args.n, args.lo
    if args.hi is None:
        sd = (m - lo) * math.sqrt(n)
        print(f"largest possible SD for {n} values >= {lo:g} with mean {m:g}: {sd:.4g} (all but one value at {lo:g})")
    else:
        sd = math.sqrt(max(0.0, (m - lo) * (args.hi - m)) * n / (n - 1))
        print(f"largest possible SD for {n} values in [{lo:g}, {args.hi:g}] with mean {m:g}: about {sd:.4g}")
    print("  a printed SD above this can't be right: check whether it is an SEM, a range or a typo first")


def regt(args):
    t = args.coef / args.se
    p = p_value("t", t, args.df) if args.df else p_value("z", t)
    print(f"{'t(' + format(args.df, 'g') + ')' if args.df else 'z'} = {t:.3f}, p = {fmt(p)}{report_p(p, args.p)}")


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "grim":
        ap = argparse.ArgumentParser(prog="issue_checks.py grim")
        ap.add_argument("cmd")
        ap.add_argument("mean")
        ap.add_argument("n", type=int)
        ap.add_argument("--items", type=int, default=1, help="items per participant summed into the mean")
        return grim(ap.parse_args())
    if len(sys.argv) > 1 and sys.argv[1] == "pcheck":
        ap = argparse.ArgumentParser(prog="issue_checks.py pcheck")
        ap.add_argument("cmd")
        ap.add_argument("test", choices=["t", "F", "chi2", "r", "z"])
        ap.add_argument("stat")
        ap.add_argument("df", type=float, nargs="*")
        ap.add_argument("--p", help="reported p, e.g. .036 or '<.05'")
        return pcheck(ap.parse_args())
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd in ("table", "tsum", "sdmax", "regt"):
        ap = argparse.ArgumentParser(prog="issue_checks.py " + cmd)
        ap.add_argument("cmd")
        if cmd == "table":
            ap.add_argument("counts")
        elif cmd == "tsum":
            for a in ("m1", "s1", "n1", "m2", "s2", "n2"):
                ap.add_argument(a, type=float)
            ap.add_argument("--sem", action="store_true", help="the spreads given are SEMs")
        elif cmd == "sdmax":
            ap.add_argument("mean", type=float)
            ap.add_argument("n", type=int)
            ap.add_argument("--lo", type=float, default=0.0)
            ap.add_argument("--hi", type=float)
        else:
            ap.add_argument("coef", type=float)
            ap.add_argument("se", type=float)
            ap.add_argument("--df", type=float)
        if cmd != "sdmax":
            ap.add_argument("--p", help="reported p, e.g. .036 or '<.05'")
        a = ap.parse_args()
        return {"table": table, "tsum": tsum, "sdmax": sdmax, "regt": regt}[cmd](a)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pdf")
    ap.add_argument("--year", type=int, help="the paper's publication year")
    ap.add_argument("--phrases", help="Problematic Paper Screener tortured-phrase CSV")
    ap.add_argument("--dois", help="write the reference list's DOIs here, for lookup_checks.py")
    ap.add_argument("--max", type=int, default=15, help="lines shown per check")
    scan(ap.parse_args())


if __name__ == "__main__":
    main()
