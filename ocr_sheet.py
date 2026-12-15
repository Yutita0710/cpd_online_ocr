"""OCR ใบลงทะเบียน Classroom แล้วเขียน CSV ตามคอลัมน์ชีต 3_ผล_OCR

ใบของแต่ละหน่วยงานวางคอลัมน์ไม่เหมือนกัน จึงหาคอลัมน์เองจาก "หัวตาราง" และ "เนื้อหา":
  - ลายเซ็นเช้า / บ่าย : หัวตารางมีคำว่า เช้า / บ่าย
  - เลขบัตร           : คอลัมน์ที่มีเลข 13 หลักมากที่สุด (หัวมีคำว่า บัตร ได้คะแนนเพิ่ม)
  - ชื่อ-สกุล          : หัวมีคำว่า ชื่อ / สกุล หรือคอลัมน์ที่เนื้อหาเป็นชื่อคน
หน้าที่ไม่มีหัวตาราง (หน้าต่อ) ใช้คอลัมน์ของหน้าก่อน
หน้าที่ไม่มีช่องลายเซ็น (หนังสือยืนยัน รายชื่อแนบ) ข้าม

OCR ใช้ OpenThai2.2-OCR-Text รันบน CPU ในเครื่อง ไม่ส่งข้อมูลออกนอก

ใช้: python ocr_sheet.py <file.pdf> <out.csv> [--list q2.csv]
  --list  รายชื่อจากระบบ (ผล Q2) ใช้ช่วยแบ่งชื่อ/สกุลเมื่อใบเขียนรวมช่องเดียว
"""
import argparse
import base64
import csv
import os
import re
import statistics
import sys

import cv2
import numpy as np

import sigcheck as sc

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL_DIR = os.path.join(HERE, "models", "OpenThai2.2-OCR-Text")
sys.path.insert(0, MODEL_DIR)
from runtime.line_engine import LineOCR  # noqa: E402

OUT_COLUMNS = ["ลำดับบนใบ", "หน้า", "เลขบัตร (OCR)", "ชื่อ (OCR)", "สกุล (OCR)",
               "ลายเซ็นเช้า (OCR)", "ลายเซ็นบ่าย (OCR)", "คะแนนลายเซ็นเช้า-บ่ายเหมือนกัน (0-1)",
               "ความมั่นใจ OCR (0-1)", "หมายเหตุ", "ชื่อ (อ่านซ้ำ)", "สกุล (อ่านซ้ำ)",
               "หมึกเช้า", "หมึกบ่าย", "เลขบัตร (ดิบ)"]
# "_img" = รูปแถว (JPEG base64) ส่งให้เบราว์เซอร์แสดงในตาราง ไม่เขียนลง CSV และหน้าเว็บไม่ส่งต่อให้ PHP

HEADER_WORDS = ("เช้า", "บ่าย", "ลำดับ", "ชื่อ", "บัตร", "CPA", "ลายมือ", "ลายเซ็น", "ลงชื่อ", "สกุล")
SIGN_WORDS = ("ลายมือ", "ลงชื่อ", "ลายเซ็น", "เช้า", "บ่าย")
NOT_NAME_WORDS = ("บริษัท", "จำกัด", "บจก", "มหาชน", "CPD", "หจก")
PREFIXES = ("นางสาว", "น.ส.", "นาย", "นาง", "คุณ")
# ลายเซ็น: จำนวนจุดหมึกในช่อง (sigcheck.ink) ช่วงนี้ขึ้น "ไม่แน่ใจ" ให้เจ้าหน้าที่ดู
# ปรับจากเฉลย (score_answers.py) ห้ามเดา
SIG_UNSURE_LOW = 150    # น้อยกว่านี้ = ไม่มี (ค่าเดิมของ sigcheck.has_signature)
SIG_UNSURE_HIGH = 400   # มี แต่หมึกน้อยกว่านี้ = ไม่แน่ใจ (เฉลย 4 ไฟล์: จับ "ไม่มี" ที่อ่านเป็น "มี" ได้ 4/7 แลกกับ "มี" จริงขึ้นไม่แน่ใจ 12/386)
TALL_ROW = 1.7          # แถวสูงกว่าค่ากลาง 1.7 เท่า = อาจมี 2 แถวที่เส้นตารางหาย
PAGE_IMG_WIDTH = 1400   # รูปทั้งหน้าที่ส่งให้หน้าต่างตรวจ (พิกเซล)
ROW_IMG_WIDTH = 900     # ความกว้างรูปแถว (พิกเซล)
CROP_SCALE = 2       # ขยายช่องชื่อก่อนอ่านซ้ำ (ทดสอบแล้ว 2 กับ 3 ได้ผลเท่ากัน)
ID_SCALES = (2, 3)   # ขนาดที่ลองเมื่ออ่านเลขบัตรซ้ำ
CROP_PAD = 12        # เผื่อขอบช่อง (พิกเซล) กันตัวอักษรริมช่องหาย
MAX_HEADER_LEN = 40   # บรรทัดยาวกว่านี้คือหัวกระดาษ (ชื่อหลักสูตร) ไม่ใช่หัวตาราง


def center(box):
    if len(box) == 4 and not hasattr(box[0], "__len__"):
        return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return sum(p[0] for p in box) / len(box), sum(p[1] for p in box) / len(box)


def digits(text):
    return re.sub(r"\D", "", text)


def ids_in(text):
    """เลข 13 หลักในข้อความ (ยอมให้มีช่องว่างหรือขีดคั่น)"""
    found = []
    for chunk in re.findall(r"[\d][\d\s\-]{11,22}[\d]", text):
        d = digits(chunk)
        if len(d) == 13:
            found.append(d)
    return found


def checksum_ok(id13):
    total = sum(int(id13[i]) * (13 - i) for i in range(12))
    return (11 - total % 11) % 10 == int(id13[12])


def drop_lead_number(text):
    """บางใบใส่เลขลำดับย่อยหน้าชื่อ เช่น "2 นางสาวสมหญิง" """
    return re.sub(r"^[\d\s.)\-]+", "", text.strip())


def looks_like_name(text):
    t = drop_lead_number(text)
    if not t or re.search(r"\d", t) or any(w in t for w in NOT_NAME_WORDS):
        return False
    thai = len(re.findall(r"[\u0E00-\u0E7F]", t))
    return thai >= 3 and thai >= 0.6 * len(t.replace(" ", ""))


def strip_prefix(text):
    t = text.strip()
    for p in PREFIXES:
        if t.startswith(p):
            return t[len(p):].strip()
    return t


def norm(text):
    return re.sub(r"[\s.]", "", text).replace("ํา", "ำ")


class NameSplitter:
    """แบ่ง "ชื่อ สกุล" ด้วยรายชื่อในระบบถ้ามี ไม่งั้นใช้คำแรกเป็นชื่อ"""

    def __init__(self, list_csv=None):
        self.people = []
        if list_csv:
            with open(list_csv, encoding="utf-8-sig") as f:
                for row in csv.DictReader(f):
                    first, last = (row.get("first_name") or "").strip(), (row.get("last_name") or "").strip()
                    if first or last:
                        self.people.append((norm(first), norm(last), first, last))

    def split(self, full):
        # ลองตัดคำนำหน้า 0, 1, 2 ครั้ง แล้วหาในระบบ
        # (ระวังชื่อที่ขึ้นต้นด้วย "คุณ" เช่น คุณานนต์ ห้ามตัดเกิน)
        candidates = [full.strip()]
        while strip_prefix(candidates[-1]) != candidates[-1] and len(candidates) < 3:
            candidates.append(strip_prefix(candidates[-1]))
        for cand in candidates:
            key = norm(cand)
            for nf, nl, first, last in self.people:
                if key == nf + nl:
                    return first, last
        rest = candidates[1] if len(candidates) > 1 else candidates[0]
        parts = rest.split()
        if len(parts) >= 2:
            return parts[0], " ".join(parts[1:])
        return rest, ""


class Layout:
    """ขอบคอลัมน์ (x) และหน้าที่ของแต่ละคอลัมน์"""

    def __init__(self, bounds, am, pm, id_col, name_cols, header_bottom):
        self.bounds, self.am, self.pm = bounds, am, pm
        self.id_col, self.name_cols, self.header_bottom = id_col, name_cols, header_bottom

    def col_of(self, x):
        for i in range(len(self.bounds) - 1):
            if self.bounds[i] <= x < self.bounds[i + 1]:
                return i
        return -1


def find_header(lines, page_h):
    kw = [ln for ln in lines
          if len(ln["text"]) <= MAX_HEADER_LEN and ln["cy"] < page_h * 0.5
          and any(w in ln["text"] for w in HEADER_WORDS)]
    if not any(any(w in ln["text"] for w in ("เช้า", "บ่าย")) for ln in kw):
        return None, None
    # หัวตารางคือกลุ่มบรรทัดรอบๆ คำว่า เช้า/บ่าย
    sign_y = [ln["cy"] for ln in kw if any(w in ln["text"] for w in ("เช้า", "บ่าย"))]
    top, bottom = min(sign_y) - 90, max(sign_y) + 45
    header = [ln for ln in lines if top <= ln["cy"] <= bottom and len(ln["text"]) <= MAX_HEADER_LEN]
    return header, bottom


def build_layout(lines, header, header_bottom, xs):
    if len(xs) >= 5:
        bounds = list(xs)
    else:
        # ไม่มีเส้นตาราง: แบ่งคอลัมน์ที่กึ่งกลางระหว่างข้อความหัวตาราง
        anchors = sorted({round(ln["cx"] / 40) * 40 for ln in header})
        mids = [(a + b) / 2 for a, b in zip(anchors, anchors[1:])]
        bounds = [0] + mids + [10 ** 6]
    layout = Layout(bounds, -1, -1, -1, [], header_bottom)

    head_text = {}
    for ln in header:
        c = layout.col_of(ln["cx"])
        head_text[c] = head_text.get(c, "") + " " + ln["text"]
    for c, t in head_text.items():
        if "เช้า" in t and layout.am < 0:
            layout.am = c
        if "บ่าย" in t and layout.pm < 0:
            layout.pm = c
    if layout.am < 0 or layout.pm < 0 or layout.am == layout.pm:
        return None

    body = [ln for ln in lines if ln["cy"] > header_bottom]
    n_cols = len(bounds) - 1
    id_score = [0.0] * n_cols
    name_score = [0] * n_cols
    for ln in body:
        c = layout.col_of(ln["cx"])
        if c < 0 or c in (layout.am, layout.pm):
            continue
        if ids_in(ln["text"]):
            id_score[c] += 1
        if looks_like_name(ln["text"]):
            name_score[c] += 1
    for c, t in head_text.items():
        if 0 <= c < n_cols and "บัตร" in t:
            id_score[c] += 0.5
    if max(id_score) >= 1:
        layout.id_col = id_score.index(max(id_score))

    labelled = [c for c, t in head_text.items()
                if ("ชื่อ" in t or "สกุล" in t) and not any(w in t for w in SIGN_WORDS)
                and 0 <= c < n_cols]
    if not labelled and max(name_score) > 0:
        labelled = [name_score.index(max(name_score))]
    if labelled:
        # รวมคอลัมน์ข้างๆ ที่ไม่มีหัว แต่เนื้อหาเป็นชื่อ (หัว "ชื่อ นามสกุล" ที่ merge หลายช่อง)
        cols = set(labelled)
        rows_seen = max(1, max(name_score))
        for c in sorted(labelled):
            for step in (-1, 1):
                k = c + step
                while 0 <= k < n_cols and k not in head_text and k not in (layout.am, layout.pm) \
                        and name_score[k] >= 0.3 * rows_seen:
                    cols.add(k)
                    k += step
        layout.name_cols = sorted(cols)
    return layout


def name_groups(lines, layout, y0, y1):
    """ตำแหน่ง y ของกลุ่มบรรทัดชื่อในช่วง y0-y1 (บรรทัดห่างกันเกิน 25px = คนละกลุ่ม)"""
    ys_c = sorted(ln["cy"] for ln in lines
                  if y0 <= ln["cy"] < y1 and layout.col_of(ln["cx"]) in layout.name_cols
                  and looks_like_name(ln["text"]))
    groups = []
    for y in ys_c:
        if groups and y - groups[-1][-1] < 25:
            groups[-1].append(y)
        else:
            groups.append([y])
    return [statistics.mean(g) for g in groups]


def split_tall_rows(rows, lines, layout):
    """แถวที่สูงผิดปกติ และมีชื่อ 2 กลุ่ม = เส้นตารางหาย 1 เส้น แบ่งครึ่งระหว่างสองกลุ่ม"""
    median = statistics.median(b - a for a, b in rows)
    out = []
    for a, b in rows:
        centers = name_groups(lines, layout, a, b)
        if b - a > median * TALL_ROW and len(centers) >= 2:
            cut = (centers[0] + centers[1]) / 2
            out += [(a, cut), (cut, b)]
        else:
            out.append((a, b))
    return out


def sig_label(mask):
    """มี / ไม่มี / ไม่แน่ใจ และจำนวนจุดหมึก"""
    count = int(np.count_nonzero(mask))
    kind = sc.has_signature(mask)
    if kind == "present" and count < SIG_UNSURE_HIGH:
        return "ไม่แน่ใจ", count
    if kind == "present":
        return "มี", count
    if kind == "line_only":
        return "ไม่มี", count
    return "ไม่มี", count


def row_bounds(lines, layout, ys):
    """ช่วง y ของแต่ละแถว: ใช้เส้นตารางถ้ามี ไม่งั้นจัดกลุ่มจากบรรทัดชื่อ/เลขบัตร"""
    if len(ys) >= 5:
        # แถวที่จุดกลางอยู่ใต้หัวตาราง (header_bottom = บรรทัด เช้า/บ่าย + 45px)
        rows = [(a, b) for a, b in zip(ys, ys[1:])
                if (a + b) / 2 > layout.header_bottom - 20 and b - a >= 30]
        if len(rows) >= 2:
            return split_tall_rows(rows, lines, layout)
    key_cols = set(layout.name_cols) | {layout.id_col}
    ys_c = sorted(ln["cy"] for ln in lines
                  if ln["cy"] > layout.header_bottom and layout.col_of(ln["cx"]) in key_cols)
    if not ys_c:
        return []
    groups = [[ys_c[0]]]
    for y in ys_c[1:]:
        if y - groups[-1][-1] < 25:
            groups[-1].append(y)
        else:
            groups.append([y])
    centers = [statistics.mean(g) for g in groups]
    gap = statistics.median([b - a for a, b in zip(centers, centers[1:])]) if len(centers) > 1 else 60
    return [(c - gap / 2, c + gap / 2) for c in centers]


def mask_ids(text):
    """ปิดเลข 13 หลัก (เลขบัตรประชาชน) ในข้อความหัวกระดาษ"""
    # รูปแบบเลขบัตร 1-4-5-2-1 (มีหรือไม่มีขีด/ช่องว่าง) ไม่โดนรหัสหลักสูตร 2-2-3-4-2
    return re.sub(r"(?<!\d)\d[\s-]?\d{4}[\s-]?\d{5}[\s-]?\d{2}[\s-]?\d(?!\d)", lambda m: "x" * len(m.group()), text)


def keep_header(header_out, lines, bottom):
    """เก็บบรรทัดหัวกระดาษ (เหนือ bottom) ไว้เทียบหน่วยงาน / หลักสูตร / วันที่"""
    if header_out is None:
        return
    for ln in sorted(lines, key=lambda ln: (ln["cy"], ln["cx"])):
        text = mask_ids(ln["text"])
        if ln["cy"] < bottom and text not in header_out:
            header_out.append(text)


def read_name_again(ocr, gray, layout, y0, y1, splitter):
    """อ่านช่องชื่อซ้ำ โดยตัดเฉพาะช่อง (เผื่อขอบ) แล้วขยาย CROP_SCALE เท่า
    อ่านทั้งหน้า ตัวอักษรเล็ก บางครั้งตกตัวซ้ำ เช่น "ปัณณ์มณี" อ่านเป็น "ปัณ์มณี"
    ใช้เป็นคำอ่านที่ 2 เท่านั้น (ถ้าใช้แทนคำอ่านแรก ผลรวมแย่ลง)"""
    texts = []
    for col in layout.name_cols:
        x0 = int(max(0, layout.bounds[col] - CROP_PAD))
        x1 = int(min(gray.shape[1], layout.bounds[col + 1] + CROP_PAD))
        crop = gray[int(max(0, y0)):int(y1), x0:x1]
        if crop.size == 0:
            continue
        crop = cv2.resize(crop, None, fx=CROP_SCALE, fy=CROP_SCALE, interpolation=cv2.INTER_CUBIC)
        lines = [(center(ln["box"])[0], ln["text"].strip()) for ln in ocr.read(crop)["lines"] if ln["text"].strip()]
        texts += [drop_lead_number(text) for _, text in sorted(lines) if looks_like_name(text)]
    full = drop_repeated_words(" ".join(texts))
    return splitter.split(full) if full else ("", "")


def drop_repeated_words(full):
    """ตัดคำที่ซ้ำติดกัน เช่น "รัตนา รัตนา บุบผา" (OCR อ่านบรรทัดเดียวกันได้ 2 กรอบ)
    เทียบหลังตัดคำนำหน้าและเครื่องหมาย เช่น "/คุณลลิตา ลลิตา" -> "/คุณลลิตา" """
    words = []
    for word in full.split():
        if words and norm(strip_prefix(re.sub(r"^[^\u0E00-\u0E7FA-Za-z]+", "", word))) == \
                norm(strip_prefix(re.sub(r"^[^\u0E00-\u0E7FA-Za-z]+", "", words[-1]))):
            continue
        words.append(word)
    return " ".join(words)


def checksum_ok_safe(id_no):
    return len(id_no) == 13 and id_no.isdigit() and checksum_ok(id_no)


def read_id_again(ocr, gray, layout, y0, y1):
    """เลขบัตรไม่ครบ 13 หลัก หรือหลักสุดท้ายคำนวณไม่ผ่าน = อ่านผิดแน่
    อ่านช่องเลขบัตรซ้ำแบบขยาย คืนค่าเลขที่หลักสุดท้ายผ่าน หรือ "" ถ้ายังไม่ได้"""
    x0 = int(max(0, layout.bounds[layout.id_col] - CROP_PAD))
    x1 = int(min(gray.shape[1], layout.bounds[layout.id_col + 1] + CROP_PAD))
    crop = gray[int(max(0, y0)):int(y1), x0:x1]
    if crop.size == 0:
        return ""
    # ลองหลายขนาด เลขที่หลักสุดท้ายผ่านในขนาดใดขนาดหนึ่งใช้ได้ (ทดสอบ 1155: แถว 2-48 ผ่านที่ 3 เท่า)
    # คืนค่า (เลขที่ผ่าน หรือ "", ตัวเลขดิบที่ยาวที่สุด ใช้ช่วยเดาคนในระบบเมื่อเป็นลายมือ)
    raw = ""
    for scale in ID_SCALES:
        big = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        text = " ".join(ln["text"] for ln in ocr.read(big)["lines"])
        good = [i for i in ids_in(text) if checksum_ok(i)]
        if good:
            return good[0], good[0]
        if len(digits(text)) > len(raw):
            raw = digits(text)[:13]
    return "", raw


def row_image(gray, y0, y1):
    """รูปแถว (ทั้งแถว รวมลายเซ็น) ย่อเหลือ ROW_IMG_WIDTH เป็น JPEG base64"""
    crop = gray[int(max(0, y0)):int(y1), :]
    if crop.size == 0:
        return ""
    scale = min(1.0, ROW_IMG_WIDTH / crop.shape[1])
    crop = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, 60])
    return base64.b64encode(buf.tobytes()).decode("ascii") if ok else ""


def read_page(ocr, gray, pno, layout_prev, splitter, header_out=None):
    page_h = gray.shape[0]
    lines = []
    for ln in ocr.read(gray)["lines"]:
        text = ln["text"].strip()
        if text:
            cx, cy = center(ln["box"])
            lines.append({"text": text, "conf": float(ln["confidence"]), "cx": cx, "cy": cy})
    try:
        xs, ys = sc.find_grid(gray)
    except (IndexError, ValueError):  # หน้าที่ไม่มีตาราง เช่น หนังสือยืนยัน
        xs, ys = [], []

    header, header_bottom = find_header(lines, page_h)
    # มีหัวตาราง (ลำดับ / บัตร) แต่ไม่มีช่องเช้า/บ่าย = รายชื่อแนบ ไม่ใช่ใบลงชื่อ
    list_only = not header and any(
        len(ln["text"]) <= MAX_HEADER_LEN and ln["cy"] < page_h * 0.5
        and ("ลำดับ" in ln["text"] or "บัตร" in ln["text"]) for ln in lines)
    if list_only:
        print(f"page {pno}: รายชื่อแนบ (ไม่มีช่องเช้า/บ่าย) ข้าม")
        keep_header(header_out, lines, header_bottom_of_list(lines, page_h))
        return [], None
    if header:
        layout = build_layout(lines, header, header_bottom, xs)
    elif layout_prev is not None and not any(w in ln["text"] for ln in lines for w in ("เรียน", "ขอรับรอง")):
        # หน้าต่อไม่มีหัวตาราง แต่อาจมีหัวกระดาษ (ชื่อหลักสูตร สถานที่) ให้ข้ามส่วนนั้น
        title_y = [ln["cy"] for ln in lines if ln["cy"] < page_h * 0.3
                   and any(w in ln["text"] for w in ("หลักสูตร", "อบรม", "วิทยากร", "สถานที่"))]
        layout = Layout(layout_prev.bounds, layout_prev.am, layout_prev.pm, layout_prev.id_col,
                        layout_prev.name_cols, max(title_y) + 25 if title_y else 0)
        if len(xs) >= 5 and len(xs) == len(layout_prev.bounds):
            layout.bounds = list(xs)
    else:
        layout = None
    if layout is None:
        print(f"page {pno}: ไม่ใช่ใบลงชื่อ (ไม่มีช่องเช้า/บ่าย) ข้าม")
        keep_header(header_out, lines, page_h)  # หนังสือรับรอง มักมีชื่อหลักสูตร / วันที่
        return [], layout_prev
    keep_header(header_out, lines, layout.header_bottom)

    out = []
    for y0, y1 in row_bounds(lines, layout, ys):
        in_row = [ln for ln in lines if y0 <= ln["cy"] < y1]
        by_col = {}
        for ln in in_row:
            by_col.setdefault(layout.col_of(ln["cx"]), []).append(ln)

        # ช่องชื่อ/เลขบัตรที่ OCR ทั้งหน้าไม่เจอ ลองอ่านเฉพาะช่องนั้นอีกครั้ง
        # (เกิดเมื่อลายเซ็นหรือตราประทับทับ ทำให้ตัวตรวจจับบรรทัดพลาด)
        for col in layout.name_cols + [layout.id_col]:
            if col < 0 or by_col.get(col):
                continue
            x0, x1 = int(max(0, layout.bounds[col])), int(min(gray.shape[1], layout.bounds[col + 1]))
            crop = gray[int(y0):int(y1), x0:x1]
            if crop.size == 0:
                continue
            for ln in ocr.read(crop)["lines"]:
                if ln["text"].strip():
                    cx, cy = center(ln["box"])
                    by_col.setdefault(col, []).append({"text": ln["text"].strip(), "conf": float(ln["confidence"]),
                                                       "cx": cx + x0, "cy": cy + y0})

        name_lines = [ln for c in layout.name_cols for ln in by_col.get(c, [])]
        name_lines.sort(key=lambda ln: ln["cx"])
        full = " ".join(drop_lead_number(ln["text"]) for ln in name_lines if looks_like_name(ln["text"]))
        full = drop_repeated_words(full)
        first, last = splitter.split(full) if full else ("", "")
        first2, last2 = read_name_again(ocr, gray, layout, y0, y1, splitter)

        id_lines = by_col.get(layout.id_col, [])
        found = [i for ln in id_lines for i in ids_in(ln["text"])]
        if not found:  # บางใบใส่เลขบัตรไว้ช่อง "ผู้ทำบัญชี" แทน
            found = [i for ln in in_row if layout.col_of(ln["cx"]) not in (layout.am, layout.pm)
                     for i in ids_in(ln["text"])]
        good = [i for i in found if checksum_ok(i)]
        id_no = (good or found or [""])[0]
        raw_id = ""
        if not checksum_ok_safe(id_no) and layout.id_col >= 0:
            again, raw_id = read_id_again(ocr, gray, layout, y0, y1)
            id_no = again or id_no
        if not id_no and id_lines:
            id_no = digits(" ".join(ln["text"] for ln in id_lines))  # เลขไม่ครบ 13 หลัก ให้ template จับ

        row_text = "".join(ln["text"] for ln in in_row).replace(" ", "")
        note = ""
        if "ไม่นับ" in row_text:
            note = "ใบระบุ ไม่นับชั่วโมง"
        elif "ยกเลิก" in row_text:
            note = "ใบระบุ ยกเลิก (ไม่นับชั่วโมง)"
        elif len(name_groups(in_row, layout, y0, y1)) >= 2:
            note = "อาจรวม 2 แถว"  # ช่องชื่อมีชื่อ 2 กลุ่ม (เส้นตารางหาย)

        def cell(col):
            x0 = int(max(0, layout.bounds[col]))
            x1 = int(min(gray.shape[1], layout.bounds[col + 1]))
            return gray[int(y0):int(y1), x0:x1]

        mask_am, mask_pm = sc.ink(cell(layout.am)), sc.ink(cell(layout.pm))
        (sig_am, ink_am), (sig_pm, ink_pm) = sig_label(mask_am), sig_label(mask_pm)
        score = sc.combo(mask_am, mask_pm) if sig_am != "ไม่มี" and sig_pm != "ไม่มี" else None

        if not (first or id_no) and sig_am == "ไม่มี" and sig_pm == "ไม่มี":
            continue  # แถวว่าง
        confs = [ln["conf"] for ln in name_lines + id_lines]
        out.append({
            "หน้า": pno, "เลขบัตร (OCR)": id_no, "ชื่อ (OCR)": first, "สกุล (OCR)": last, "ชื่อ (อ่านซ้ำ)": first2, "สกุล (อ่านซ้ำ)": last2,
            "ลายเซ็นเช้า (OCR)": sig_am, "ลายเซ็นบ่าย (OCR)": sig_pm, "หมึกเช้า": ink_am, "หมึกบ่าย": ink_pm,
            "เลขบัตร (ดิบ)": "" if checksum_ok_safe(id_no) else (raw_id or digits(id_no)), "_img": row_image(gray, y0, y1),
            # ตำแหน่งแถวบนหน้า (สัดส่วน 0-1 ของความสูงหน้า) ใช้ไฮไลต์แถวบนรูปหน้าในเบราว์เซอร์
            "_y0": round(max(0, y0) / page_h, 4), "_y1": round(min(page_h, y1) / page_h, 4),
            "คะแนนลายเซ็นเช้า-บ่ายเหมือนกัน (0-1)": "" if score is None else round(score, 3),
            "ความมั่นใจ OCR (0-1)": round(min(confs), 3) if confs else "",
            "หมายเหตุ": note,
        })
    print(f"page {pno}: {len(out)} แถว (am col {layout.am}, pm col {layout.pm}, "
          f"id col {layout.id_col}, name cols {layout.name_cols})")
    return out, layout


def load_ocr():
    return LineOCR(MODEL_DIR, threads=2)


def header_bottom_of_list(lines, page_h):
    """รายชื่อแนบ: เก็บเฉพาะเหนือบรรทัดหัวตาราง (ลำดับ / บัตร) ไม่เอารายชื่อคน"""
    ys = [ln["cy"] for ln in lines if len(ln["text"]) <= MAX_HEADER_LEN and ln["cy"] < page_h * 0.5
          and ("ลำดับ" in ln["text"] or "บัตร" in ln["text"])]
    return min(ys) if ys else 0


def page_image(gray):
    """รูปทั้งหน้า ย่อให้กว้าง PAGE_IMG_WIDTH เป็น JPEG base64 (แสดงในหน้าต่างตรวจ ไม่เก็บที่ server)"""
    scale = min(1.0, PAGE_IMG_WIDTH / gray.shape[1])
    small = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 70])
    return base64.b64encode(buf.tobytes()).decode("ascii") if ok else ""


def process_pdf(pdf_path, list_csv=None, ocr=None, header_out=None, pages_out=None):
    """OCR ทั้งไฟล์ คืนค่า list ของ dict ตามคอลัมน์ OUT_COLUMNS (ใช้ทั้งจาก command line และ ocr_api.py)
    header_out: ถ้าส่ง list มา จะเติมบรรทัดหัวกระดาษ (ชื่อหลักสูตร หน่วยงาน วันที่) ให้
    pages_out: ถ้าส่ง list มา จะเติมรูปแต่ละหน้า (JPEG base64) ให้"""
    if ocr is None:
        ocr = load_ocr()
    splitter = NameSplitter(list_csv)
    rows, layout = [], None
    for pno, gray in enumerate(sc.render(pdf_path), 1):
        if pages_out is not None:
            pages_out.append(page_image(gray))
        page_rows, layout = read_page(ocr, gray, pno, layout, splitter, header_out)
        rows += page_rows
    for i, row in enumerate(rows, 1):
        row["ลำดับบนใบ"] = i
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("pdf")
    parser.add_argument("out_csv")
    parser.add_argument("--list")
    args = parser.parse_args()

    rows = process_pdf(args.pdf, args.list)
    with open(args.out_csv, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=OUT_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    print("saved", args.out_csv, len(rows), "rows")


if __name__ == "__main__":
    main()
