"""วัดความแม่นของ OCR เทียบกับไฟล์เฉลย (จาก build_answer_key.py)

  python score_answers.py <เฉลย.xlsx> [--csv-dir DIR]

ไม่ใส่ --csv-dir = รัน OCR ใหม่ทุกไฟล์ด้วย ocr_sheet.py ตัวปัจจุบัน
ใส่ --csv-dir   = ใช้ผล OCR ที่มีอยู่ (ไฟล์ <ชื่อชีต>.csv)
นับเฉพาะแถวที่ช่อง "ตรวจแล้ว" = ใช่

แต่ละแถวเฉลยจับคู่กับแถว OCR ในหน้าเดียวกันที่ตรงมากที่สุด (เลขบัตร ชื่อ สกุล)
ชื่อเทียบแบบเดียวกับหน้าเว็บ: ตัดช่องว่าง จุด คำนำหน้า และใช้คำอ่านซ้ำได้
"""
import argparse
import csv
import os
import re

from openpyxl import load_workbook

import ocr_sheet

FIELDS = ["เลขบัตร", "ชื่อ", "สกุล", "เช้า", "บ่าย"]


def clean(text):
    text = re.sub(r"[\s.\u00a0]", "", str(text or "")).replace("\u0e4d\u0e32", "\u0e33")  # ํา -> ำ
    return text


def first_variants(text):
    raw = clean(text)
    return {raw, clean(ocr_sheet.strip_prefix(str(text or "")))}


def read_answers(path):
    wb = load_workbook(path, data_only=True)
    files = {}
    guide = wb["วิธีกรอก"]
    for row in guide.iter_rows(values_only=True):
        if row[0] and row[1] and str(row[1]).lower().endswith(".pdf"):
            files[str(row[0])] = str(row[1])
    answers = {}
    for name in files:
        ws = wb[name]
        header = [c.value for c in ws[1]]
        rows = []
        for values in ws.iter_rows(min_row=2, values_only=True):
            row = {h: ("" if v is None else str(v).strip()) for h, v in zip(header, values) if h}
            if row.get("ตรวจแล้ว") == "ใช่" and "ไม่มีในใบ" not in row.get("หมายเหตุ", ""):
                rows.append(row)
        answers[name] = rows
    return files, answers


def ocr_rows(name, pdf, csv_dir, ocr):
    if csv_dir:
        with open(os.path.join(csv_dir, name + ".csv"), encoding="utf-8-sig") as f:
            return list(csv.DictReader(f))
    return [{k: str(v) for k, v in row.items()} for row in ocr_sheet.process_pdf(pdf, None, ocr)]


def field_ok(answer, row):
    """คืนค่า dict ช่อง -> ถูกไหม"""
    readings = [(row.get("ชื่อ (OCR)", ""), row.get("สกุล (OCR)", "")),
                (row.get("ชื่อ (อ่านซ้ำ)", ""), row.get("สกุล (อ่านซ้ำ)", ""))]
    first_ok = any(clean(answer["ชื่อ (เฉลย)"]) in first_variants(f) for f, _ in readings)
    last_ok = any(clean(answer["สกุล (เฉลย)"]) == clean(l) for _, l in readings)
    full = clean(answer["ชื่อ (เฉลย)"]) + clean(answer["สกุล (เฉลย)"])
    if any(any(v + clean(l) == full for v in first_variants(f)) for f, l in readings):
        first_ok = last_ok = True  # แบ่งชื่อ/สกุลคนละที่
    return {
        "เลขบัตร": re.sub(r"\D", "", answer["เลขบัตร (เฉลย)"]) == re.sub(r"\D", "", row.get("เลขบัตร (OCR)", "")),
        "ชื่อ": first_ok,
        "สกุล": last_ok,
        # "ไม่แน่ใจ" = ส่งให้เจ้าหน้าที่ดู ไม่นับว่าผิด (นับแยกใน score_file)
        "เช้า": answer["เช้า (เฉลย)"] == row.get("ลายเซ็นเช้า (OCR)", "") or row.get("ลายเซ็นเช้า (OCR)") == "ไม่แน่ใจ",
        "บ่าย": answer["บ่าย (เฉลย)"] == row.get("ลายเซ็นบ่าย (OCR)", "") or row.get("ลายเซ็นบ่าย (OCR)") == "ไม่แน่ใจ",
    }


def score_file(answers, rows):
    total = {f: 0 for f in FIELDS}
    wrong = []
    used = set()
    unsure = 0
    for answer in answers:
        page = answer.get("หน้า", "")
        best, best_score, best_ok = None, -1, None
        for i, row in enumerate(rows):
            if i in used or str(row.get("หน้า", "")) != str(page):
                continue
            ok = field_ok(answer, row)
            score = ok["เลขบัตร"] * 2 + ok["ชื่อ"] + ok["สกุล"]
            if score > best_score:
                best, best_score, best_ok = i, score, ok
        if best is None or best_score == 0:
            wrong.append((answer, "OCR ไม่เห็นแถวนี้", None))
            continue
        used.add(best)
        unsure += [rows[best].get("ลายเซ็นเช้า (OCR)"), rows[best].get("ลายเซ็นบ่าย (OCR)")].count("ไม่แน่ใจ")
        for f in FIELDS:
            total[f] += best_ok[f]
        bad = [f for f in FIELDS if not best_ok[f]]
        if bad:
            wrong.append((answer, ", ".join(bad), rows[best]))
    total["ลายเซ็นไม่แน่ใจ"] = unsure
    return total, wrong


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("answer_xlsx")
    parser.add_argument("--csv-dir")
    args = parser.parse_args()

    files, answers = read_answers(args.answer_xlsx)
    ocr = None if args.csv_dir else ocr_sheet.load_ocr()
    grand = {f: 0 for f in FIELDS}
    grand_n = 0
    for name, pdf in files.items():
        if not answers[name]:
            print(f"{name}: ยังไม่มีแถวที่ ตรวจแล้ว = ใช่")
            continue
        total, wrong = score_file(answers[name], ocr_rows(name, pdf, args.csv_dir, ocr))
        n = len(answers[name])
        grand_n += n
        for f in FIELDS:
            grand[f] += total[f]
        print(f"\n{name}: {n} แถว  " + "  ".join(f"{f} {total[f]}/{n}" for f in FIELDS)
              + f"  (ลายเซ็นไม่แน่ใจ ส่งให้คนดู {total['ลายเซ็นไม่แน่ใจ']} ช่อง)")
        for answer, what, row in wrong:
            got = "" if row is None else f" | OCR: {row.get('เลขบัตร (OCR)', '')} {row.get('ชื่อ (OCR)', '')} {row.get('สกุล (OCR)', '')}"
            print(f"  หน้า {answer.get('หน้า', '')} {answer['ชื่อ (เฉลย)']} {answer['สกุล (เฉลย)']}: ผิด {what}{got}")
    if grand_n:
        print(f"\nรวม {grand_n} แถว  " + "  ".join(f"{f} {grand[f] * 100 / grand_n:.1f}%" for f in FIELDS))


if __name__ == "__main__":
    main()
