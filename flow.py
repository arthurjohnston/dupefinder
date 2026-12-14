import sys
import pymupdf as fitz

FD = "/usr/share/fonts/truetype/dejavu/"
REG, BOLD, MONO = fitz.Font(fontfile=FD + "DejaVuSans.ttf"), fitz.Font(fontfile=FD + "DejaVuSans-Bold.ttf"), fitz.Font(fontfile=FD + "DejaVuSansMono-Bold.ttf")

def rgb(h):
    h = h.lstrip("#"); return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))

KIND = {  # fill, stroke, badge
    "src":   ("#DCEBFA", "#2F6DB5", "DATA SOURCE"),
    "auto":  ("#E2F3DF", "#3C8D3A", "AUTOMATIC"),
    "ai":    ("#ECE2FA", "#7B4FC4", "AI AGENT"),
    "human": ("#FFE6CC", "#D9822B", "HUMAN"),
    "store": ("#ECECEC", "#6E6E6E", "DATA STORE"),
}

W = 2200
M, GAP = 30, 40
LANE_W = (W - 2 * M - 2 * GAP) / 3
PAD = 16
BW = LANE_W - 2 * PAD
FS_T, FS_B, FS_O = 15, 12.5, 12

def wrap(text, font, fs, width):
    out = []
    for para in text.split("\n"):
        line = ""
        for w in para.split(" "):
            t = (line + " " + w).strip()
            if font.text_length(t, fs) <= width or not line:
                line = t
            else:
                out.append(line); line = w
        out.append(line)
    return out

def box_layout(b, width):
    inner = width - 24
    title = wrap(b["t"], MONO if b.get("mono", True) else BOLD, FS_T, inner - 95)
    body = wrap(b.get("d", ""), REG, FS_B, inner) if b.get("d") else []
    outl = wrap("→ " + b["o"], REG, FS_O, inner) if b.get("o") else []
    h = 12 + len(title) * 19 + (6 + len(body) * 16.5 if body else 0) + (5 + len(outl) * 16 if outl else 0) + 12
    return title, body, outl, h

def draw_box(page, x, y, width, b, min_h=0):
    fill, stroke, badge = KIND[b["k"]]
    title, body, outl, h = box_layout(b, width)
    h = max(h, min_h)
    r = fitz.Rect(x, y, x + width, y + h)
    page.draw_rect(r, color=rgb(stroke), fill=rgb(fill), width=2 if b["k"] != "human" else 2.6,
                   radius=0.06 if b["k"] != "store" else 0.2,
                   dashes="[6 4] 0" if b["k"] == "store" else None)
    # badge
    bw = BOLD.text_length(badge, 9) + 12
    br = fitz.Rect(x + width - bw - 8, y + 8, x + width - 8, y + 24)
    page.draw_rect(br, color=rgb(stroke), fill=rgb(stroke), radius=0.4)
    page.insert_text((br.x0 + 6, br.y1 - 4.5), badge, fontname="B", fontsize=9, color=(1, 1, 1))
    cy = y + 12
    tf = "M" if b.get("mono", True) else "B"
    for ln in title:
        cy += 15.5; page.insert_text((x + 12, cy), ln, fontname=tf, fontsize=FS_T, color=rgb("#1d1d1d")); cy += 3.5
    if body:
        cy += 6
        for ln in body:
            cy += 13; page.insert_text((x + 12, cy), ln, fontname="R", fontsize=FS_B, color=rgb("#2a2a2a")); cy += 3.5
    if outl:
        cy += 5
        for ln in outl:
            cy += 12.5; page.insert_text((x + 12, cy), ln, fontname="R", fontsize=FS_O, color=rgb("#555555")); cy += 3.5
    return r

def arrow(page, pts, color="#444444", width=2.2, dashed=False):
    c = rgb(color)
    for a, b in zip(pts, pts[1:]):
        page.draw_line(a, b, color=c, width=width, dashes="[7 5] 0" if dashed else None)
    (x1, y1), (x2, y2) = pts[-2], pts[-1]
    v = fitz.Point(x2 - x1, y2 - y1); n = abs(v) or 1; v = v / n
    p = fitz.Point(-v.y, v.x); tip = fitz.Point(x2, y2); s = 11
    page.draw_polyline([tip - v * s + p * s * 0.5, tip, tip - v * s - p * s * 0.5], color=c, fill=c, width=1, closePath=True)

# ---------------------------------------------------------------- content
SOURCES = [
    [("The General Index", "A public index of the word sequences in ~107 million research papers"),
     ("Retraction Watch", "Database of retracted papers"),
     ("OpenAlex abstracts", "The abstracts of every paper in a research field")],
    [("Open-access copies", "Publishers, preprint servers and university repositories"),
     ("Paywalled papers", "Downloaded by hand where needed"),
     ("Scholarly metadata", "OpenAlex, ORCID, Crossref, Europe PMC: authors, institutions, funders")],
    [("Journal and university websites", "Editor and research-integrity contacts"),
     ("Sent-email record", "What was actually sent for each case")],
]

M_ = dict(mono=False)
LANES = [
    ("① Finding candidate pairs", "across the whole index", [
        dict(k="auto", t="Sample the index", d="Keep a consistent 1-in-8 sample of every paper's five-word phrases", **M_),
        dict(k="auto", t="Pair up papers", d="Find papers that share unusual phrases; phrases found in many papers are ignored as stock wording", **M_),
        dict(k="auto", t="Filter out innocent explanations", d="Keep pairs where at least 15% of one paper is shared; drop the same paper listed twice, pairs with shared authors, and catalogue errors", **M_),
        dict(k="auto", t="Rank the leads", d="Pairs whose abstracts share a long word-for-word passage go first; papers already retracted are set aside", **M_),
        dict(k="auto", t="Second route: scan abstracts", d="Compare every abstract in a field directly, then filter the same way", **M_),
        dict(k="human", t="Confirm abstract-scan leads", d="A person picks the pairs worth a full-text check", **M_),
    ]),
    ("② Checking the full text", "for each lead", [
        dict(k="auto", t="Download both papers", d="Open-access copies from publishers and repositories", **M_),
        dict(k="human", t="Fetch the rest by hand", d="Paywalled or hard-to-find PDFs", **M_),
        dict(k="auto", t="Measure the overlap", d="Find every passage of 10+ identical words, check each PDF really is the paper it claims to be, and match copied tables of numbers", o="real overlap / copied data / no real overlap", **M_),
        dict(k="auto", t="Build a comparison page", d="Every shared passage shown side by side as images from both PDFs, matching words highlighted", **M_),
        dict(k="auto", t="Look up the authors", d="Who they are, where they work now, and who funded the work", **M_),
    ]),
    ("③ Review and reporting", "for each confirmed case", [
        dict(k="ai", t="First read by an AI agent", d="Classifies the pair (copying from others, self-reuse, legitimate reuse...) and lists what a person should check", **M_),
        dict(k="human", t="Human verdict", d="A person reads both bylines and both documents and decides; their verdict always overrides the AI's", **M_),
        dict(k="ai", t="Case preparation by an AI agent", d="Looks for other sources of the text, weighs how serious the case is, finds journal and institution contacts", **M_),
        dict(k="auto", t="Report package", d="Public comparison page, evidence images and draft emails", **M_),
        dict(k="human", t="Check and send", d="A person reviews the drafts, emails the journals and institutions, and posts the finding on PubPeer", **M_),
        dict(k="auto", t="Track and publish", d="Record what was sent; publish the case pages on a public website", **M_),
    ]),
]

STORES = [
    ("state.sqlite3", "Retrieval bookkeeping: what was tried, DOI, OA status, file path"),
    ("library.sqlite3", "Papers, authors, citations, paragraphs + embeddings, LSH buckets, potential_dupes"),
    ("gi.sqlite3", "Leads, fulltext verdicts, agent_reviews, reviews, metadata caches, report_sends"),
    ("data/dupe_publisher/GI-NN/", "Per-case findings, sources, tables.json, contacts, drafts, notes"),
]

# ---------------------------------------------------------------- layout
def lane_x(i): return M + i * (LANE_W + GAP)

def render(out_jpg, zoom):
    VG = 30  # vertical gap between boxes (room for arrows)
    src_h = []
    for grp in SOURCES:
        cols = 2; cw = (LANE_W - 10) / cols
        rows = []
        for j in range(0, len(grp), cols):
            rows.append(max(box_layout(dict(k="src", t=t, d=d, mono=False), cw)[3] for t, d in grp[j:j + cols]))
        src_h.append(sum(rows) + 10 * (len(rows) - 1))
    SRC_Y = 150
    LANE_Y = SRC_Y + max(src_h) + 60
    lane_h = [sum(box_layout(b, BW)[3] for b in bs) + VG * (len(bs) - 1) for _, _, bs in LANES]
    LANE_H = 70 + max(lane_h) + 50
    H = LANE_Y + LANE_H + 60

    doc = fitz.open(); page = doc.new_page(width=W, height=H)
    page.insert_font(fontname="R", fontfile=FD + "DejaVuSans.ttf")
    page.insert_font(fontname="B", fontfile=FD + "DejaVuSans-Bold.ttf")
    page.insert_font(fontname="M", fontfile=FD + "DejaVuSansMono-Bold.ttf")
    page.draw_rect(page.rect, fill=(1, 1, 1), color=None)

    page.insert_text((M, 58), "How copied research papers are found and reported", fontname="B", fontsize=32, color=rgb("#111111"))
    page.insert_text((M, 92), "Data sources at the top; each column is one stage, read top to bottom. Box colour shows who does each step.",
                     fontname="R", fontsize=16, color=rgb("#444444"))
    # legend
    lx = W - M - 4 * 175
    for i, k in enumerate(["src", "auto", "ai", "human"]):
        fill, stroke, badge = KIND[k]
        r = fitz.Rect(lx + i * 175, 36, lx + i * 175 + 160, 76)
        page.draw_rect(r, color=rgb(stroke), fill=rgb(fill), width=2.6 if k == "human" else 2, radius=0.15)
        label = {"src": "Data source", "auto": "Automatic script", "ai": "AI agent", "human": "Human step"}[k]
        page.insert_text((r.x0 + (160 - BOLD.text_length(label, 14)) / 2, r.y0 + 26), label, fontname="B", fontsize=14, color=rgb(stroke))
    page.insert_text((M, 128), "DATA SOURCES", fontname="B", fontsize=14, color=rgb("#2F6DB5"))

    # sources
    for i, grp in enumerate(SOURCES):
        x0 = lane_x(i); cw = (LANE_W - 10) / 2; y = SRC_Y
        for j in range(0, len(grp), 2):
            row = grp[j:j + 2]
            rh = max(box_layout(dict(k="src", t=t, d=d, mono=False), cw)[3] for t, d in row)
            for c, (t, d) in enumerate(row):
                b = dict(k="src", t=t, d=d, mono=False)
                # stretch to row height
                fill, stroke, _ = KIND["src"]
                draw_box(page, x0 + c * (cw + 10), y, cw, b, min_h=rh)
            y += rh + 10
        cx = x0 + LANE_W / 2
        arrow(page, [(cx, SRC_Y + src_h[i] + 6), (cx, LANE_Y - 4)], color="#2F6DB5", width=3)

    # lanes
    step_rects = []
    for i, (name, sub, boxes) in enumerate(LANES):
        x0 = lane_x(i)
        page.draw_rect(fitz.Rect(x0, LANE_Y, x0 + LANE_W, LANE_Y + LANE_H), color=rgb("#C9C9C9"), fill=rgb("#F6F6F4"), width=1.5, radius=0.02)
        page.insert_text((x0 + PAD, LANE_Y + 34), name, fontname="B", fontsize=21, color=rgb("#111111"))
        page.insert_text((x0 + PAD, LANE_Y + 56), sub, fontname="R", fontsize=14, color=rgb("#555555"))
        y = LANE_Y + 70; rects = []
        for j, b in enumerate(boxes):
            r = draw_box(page, x0 + PAD, y, BW, b)
            if rects and not (i == 0 and j == 4):
                arrow(page, [(r.x0 + BW / 2, rects[-1].y1 + 2), (r.x0 + BW / 2, r.y0 - 2)])
            rects.append(r); y = r.y1 + VG
        step_rects.append(rects)

    L2, L3, L4 = step_rects
    # lane 2 tiers -> lane 3 select
    a, b = L2[3], L3[0]
    gx = a.x1 + GAP / 2 + PAD / 2
    arrow(page, [(a.x1, a.y0 + 30), (gx, a.y0 + 30), (gx, b.y0 + 30), (b.x0, b.y0 + 30)], width=3)
    page.insert_text((a.x0 + 10, a.y1 + 22), "A second way in, without the index:", fontname="R", fontsize=12, color=rgb("#555555"))
    # abstract scan human confirm -> lane 3 measure
    a, b = L2[5], L3[2]
    gx2 = gx + 8
    arrow(page, [(a.x1, a.y0 + 40), (gx2, a.y0 + 40), (gx2, b.y0 + 40), (b.x0, b.y0 + 40)], width=2.4, dashed=True)
    # lane 3 -> lane 4
    a, b = L3[4], L4[0]
    gx3 = a.x1 + GAP / 2 + PAD / 2
    arrow(page, [(a.x1, a.y0 + 30), (gx3, a.y0 + 30), (gx3, b.y0 + 30), (b.x0, b.y0 + 30)], width=3)
    page.insert_text((M, H - 22), "AI generated", fontname="R", fontsize=14, color=rgb("#666666"))

    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
    pix.save(out_jpg, jpg_quality=92)
    doc.save(out_jpg.rsplit(".", 1)[0] + ".pdf")
    print(out_jpg, pix.width, pix.height)

render(sys.argv[1], float(sys.argv[2]) if len(sys.argv) > 2 else 1.0)
