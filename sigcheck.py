"""Prototype: split CPD sign-in sheet into cells, check signatures.
Step 1 layout -> Step 2 signature present? -> Step 3 morning vs afternoon score.
OCR (names / ID number) is a separate pluggable step, not in this file."""
import sys, os, csv
import cv2
import numpy as np
import pymupdf

DPI = 200
SIM_PASS = 0.60   # combined score >= pass -> same hand (tuned on sample, retune with real data)
SIM_FLAG = 0.45   # between flag and pass -> review; below -> strong review


def render(pdf):
    for page in pymupdf.open(pdf):
        pix = page.get_pixmap(dpi=DPI, colorspace=pymupdf.csGRAY)
        yield np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w)


def find_grid(gray):
    """Return sorted x-lines and y-lines of the table."""
    bw = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C,
                               cv2.THRESH_BINARY_INV, 25, 15)
    h, w = bw.shape
    hor = cv2.morphologyEx(bw, cv2.MORPH_OPEN,
                           cv2.getStructuringElement(cv2.MORPH_RECT, (w // 5, 1)))
    ver = cv2.morphologyEx(bw, cv2.MORPH_OPEN,
                           cv2.getStructuringElement(cv2.MORPH_RECT, (1, h // 40)))
    ys = cluster(np.where(hor.sum(axis=1) > w * 255 * 0.45)[0])
    xs = cluster(np.where(ver.sum(axis=0) > h * 255 * 0.15)[0])
    xs = [x for x in xs if 20 < x < w - 20]  # drop page-edge lines
    return xs, split_rows(ys)


def split_rows(ys):
    """Fill row lines that were hidden (e.g. covered by a signature)."""
    hs = [b - a for a, b in zip(ys, ys[1:])]
    med = sorted(hs[1:])[len(hs[1:]) // 2]  # skip header row
    out = [ys[0]]
    for a, b in zip(ys, ys[1:]):
        n = max(1, round((b - a) / med)) if (b - a) > med * 1.5 else 1
        out += [a + (b - a) * k // n for k in range(1, n + 1)]
    return out


def cluster(idx, gap=6):
    out, cur = [], []
    for i in idx:
        if cur and i - cur[-1] > gap:
            out.append(int(np.mean(cur)))
            cur = []
        cur.append(i)
    if cur:
        out.append(int(np.mean(cur)))
    return out


def ink(cell):
    """Binary ink mask of a cell, border lines trimmed."""
    m = 10
    c = cell[m:-m, m:-m]
    if c.size == 0 or min(c.shape[:2]) < 32:
        # cell is empty or too small (row cut off at page edge): no ink
        return np.zeros(c.shape[:2], np.uint8)
    bw = cv2.adaptiveThreshold(c, 255, cv2.ADAPTIVE_THRESH_MEAN_C,
                               cv2.THRESH_BINARY_INV, 31, 12)
    bw = cv2.morphologyEx(bw, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    # drop specks and border bleed: keep only pieces with enough ink
    n, lab, st, _ = cv2.connectedComponentsWithStats(bw)
    keep = np.zeros_like(bw)
    for i in range(1, n):
        if st[i, cv2.CC_STAT_AREA] >= 80:
            keep[lab == i] = 255
    return keep


def has_signature(mask):
    """present / blank / line_only. A struck-through blank is one flat line."""
    ys, xs = np.where(mask > 0)
    if len(xs) < 150:
        return "blank"
    bw_ = xs.max() - xs.min() + 1
    # one flat line: most ink sits in a thin horizontal band (ticks allowed)
    band = max(3, int(mask.shape[0] * 0.12))
    rowsum = np.convolve((mask > 0).sum(axis=1), np.ones(band), "valid")
    if bw_ > mask.shape[1] * 0.6 and rowsum.max() / len(xs) > 0.8:
        return "line_only"
    return "present"


def norm(mask, size=(160, 64)):
    ys, xs = np.where(mask > 0)
    crop = mask[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    crop = cv2.resize(crop, size, interpolation=cv2.INTER_AREA)
    return (crop > 40).astype(np.uint8)


def similarity(a, b):
    """Dice overlap after small dilation; best of a few small shifts."""
    k = np.ones((5, 5), np.uint8)
    na, nb = norm(a), norm(b)
    da, db = cv2.dilate(na, k), cv2.dilate(nb, k)
    best = 0.0
    for dy in (-3, 0, 3):
        for dx in (-6, 0, 6):
            s = np.roll(np.roll(db, dy, 0), dx, 1)
            inter = (na & s).sum() + (da & nb).sum()
            best = max(best, inter / (na.sum() + nb.sum() + 1e-9))
    return float(best)


SAME_HAND = 0.78  # two DIFFERENT people with this score -> possible impersonation


def mark_similar_people(rows):
    """Flag people whose morning signature looks like another person on the sheet.
    O(n^2): for thousands of people compare only within one file/course."""
    ok = [r for r in rows if r["am"] == "present"]
    for r in rows:
        r["similar_to"] = ""
    for i, a in enumerate(ok):
        for b in ok[i + 1:]:
            if combo(a["_am"], b["_am"]) >= SAME_HAND:
                a["similar_to"] += f"{b[chr(115)+chr(101)+chr(113)]} "
                b["similar_to"] += f"{a[chr(115)+chr(101)+chr(113)]} "


def combo(a, b):
    import evalsig as ev  # lazy import, evalsig imports this module
    return (ev.chamfer_score(a, b) + ev.hog_score(a, b) + similarity(a, b)) / 3


def main(pdf, outdir):
    os.makedirs(outdir, exist_ok=True)
    rows = []
    for pno, gray in enumerate(render(pdf), 1):
        xs, ys = find_grid(gray)
        print(f"page {pno}: {len(xs)} vlines, {len(ys)} hlines")
        # vertical lines: no, title, first, last, CPD | AM | PM | ID | CPA
        if len(xs) < 9:
            print("  grid not found, skip")
            continue
        for r in range(1, len(ys) - 1):  # skip header row
            y0, y1 = ys[r], ys[r + 1]
            if y1 - y0 < 30:
                continue
            am = gray[y0:y1, xs[5]:xs[6]]
            pm = gray[y0:y1, xs[6]:xs[7]]
            ma, mp = ink(am), ink(pm)
            sa, sp = has_signature(ma), has_signature(mp)
            score = combo(ma, mp) if sa == sp == "present" else None
            rows.append(dict(page=pno, row=r, am=sa, pm=sp,
                             score=None if score is None else round(score, 3),
                             _am=ma, _pm=mp))
            cv2.imwrite(f"{outdir}/p{pno}_r{r:02d}_am.png", am)
            cv2.imwrite(f"{outdir}/p{pno}_r{r:02d}_pm.png", pm)
    for i, r in enumerate(rows, 1):
        r["seq"] = i
        if r["am"] != "present" or r["pm"] != "present":
            r["verdict"] = "no_signature"
        elif r["score"] >= SIM_PASS:
            r["verdict"] = "match"
        elif r["score"] >= SIM_FLAG:
            r["verdict"] = "review"
        else:
            r["verdict"] = "review_low"  # prototype never auto-rejects a signature
    mark_similar_people(rows)
    with open(f"{outdir}/result.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["seq", "page", "row", "am", "pm", "score", "verdict", "similar_to"],
                           extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    for r in rows:
        print(r["seq"], r["am"], r["pm"], r["score"], r["verdict"])


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])



