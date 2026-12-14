"""Compare signature-matching methods without hand labels.
Genuine pair  = morning + afternoon of the SAME row (same person).
Impostor pair = morning of row i + afternoon of row j (different people).
A good method scores genuine pairs higher than impostor pairs (AUC near 1)."""
import sys
import numpy as np
import cv2
import pymupdf
import sigcheck as sc


def load_cells(pdf):
    cells = []
    for pno, gray in enumerate(sc.render(pdf), 1):
        xs, ys = sc.find_grid(gray)
        for r in range(1, len(ys) - 1):
            y0, y1 = ys[r], ys[r + 1]
            am, pm = gray[y0:y1, xs[5]:xs[6]], gray[y0:y1, xs[6]:xs[7]]
            ma, mp = sc.ink(am), sc.ink(pm)
            if sc.has_signature(ma) == "present" and sc.has_signature(mp) == "present":
                cells.append((pno, r, ma, mp))
    return cells


def tight(mask, h=96):
    """Crop to ink, scale so height = h (keeps aspect), pad to canvas."""
    ys, xs = np.where(mask > 0)
    c = mask[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    s = h / max(c.shape)
    c = cv2.resize(c, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    canvas = np.zeros((h + 16, h + 16), np.uint8)
    y, x = (canvas.shape[0] - c.shape[0]) // 2, (canvas.shape[1] - c.shape[1]) // 2
    canvas[y:y + c.shape[0], x:x + c.shape[1]] = c
    return (canvas > 60).astype(np.uint8)


def chamfer_score(a, b):
    ta, tb = tight(a), tight(b)
    da = cv2.distanceTransform(1 - ta, cv2.DIST_L2, 3)
    db = cv2.distanceTransform(1 - tb, cv2.DIST_L2, 3)
    pa, pb = ta > 0, tb > 0
    d = (db[pa].mean() + da[pb].mean()) / 2
    return float(np.exp(-d / 6.0))


def hog_score(a, b):
    from skimage.feature import hog
    def f(m):
        blur = cv2.GaussianBlur(cv2.resize(tight(m) * 255, (112, 112)), (5, 5), 0)
        return hog(blur, orientations=9, pixels_per_cell=(16, 16), cells_per_block=(2, 2))
    fa, fb = f(a), f(b)
    return float(fa @ fb / (np.linalg.norm(fa) * np.linalg.norm(fb) + 1e-9))


def feat_score(a, b):
    """Size-free cues: aspect ratio, ink density, stroke count of components."""
    def f(m):
        ys, xs = np.where(m > 0)
        w, h = xs.max() - xs.min() + 1, ys.max() - ys.min() + 1
        n = cv2.connectedComponents(m)[0] - 1
        return np.array([np.log(w / h), (m > 0).sum() / (w * h), n / 5.0])
    d = np.abs(f(a) - f(b))
    return float(np.exp(-d.sum() * 2))


def auc(gen, imp):
    g, i = np.array(gen), np.array(imp)
    return float((g[:, None] > i[None, :]).mean() + 0.5 * (g[:, None] == i[None, :]).mean())


METHODS = {"dice": sc.similarity, "chamfer": chamfer_score, "hog": hog_score, "feat": feat_score}


def main(pdf):
    cells = load_cells(pdf)
    n = len(cells)
    print("cells with both signatures:", n)
    res = {}
    for name, fn in METHODS.items():
        gen = [fn(c[2], c[3]) for c in cells]
        imp = [fn(cells[i][2], cells[j][3]) for i in range(n) for j in range(n) if i != j]
        res[name] = (gen, imp)
        print(f"{name:8s} AUC={auc(gen, imp):.3f}  genuine mean={np.mean(gen):.3f}  impostor mean={np.mean(imp):.3f}")
    # combined: average of ranks of best methods
    combo = lambda a, b: (chamfer_score(a, b) + hog_score(a, b) + sc.similarity(a, b)) / 3
    gen = [combo(c[2], c[3]) for c in cells]
    imp = [combo(cells[i][2], cells[j][3]) for i in range(n) for j in range(n) if i != j]
    print(f"combo    AUC={auc(gen, imp):.3f}  genuine mean={np.mean(gen):.3f}  impostor mean={np.mean(imp):.3f}")
    # threshold where 1% of impostors pass
    t = np.percentile(imp, 99)
    print("score that only 1% of different-person pairs reach:", round(float(t), 3),
          "-> genuine pairs above it:", round(float((np.array(gen) >= t).mean()), 3))


if __name__ == "__main__":
    main(sys.argv[1])
