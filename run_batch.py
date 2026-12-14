"""ทำไฟล์ผลเทียบหลายหลักสูตรในครั้งเดียว

  python run_batch.py <template.xlsx> <ระบบ_หลายหลักสูตร.xlsx> <ocr_dir> <out_dir>

  ระบบ_หลายหลักสูตร.xlsx  ชีต Q1 และ Q2 = ผลจาก query_pending_acc_multi.sql (มีคอลัมน์ course_code)
  ocr_dir                  ไฟล์ ocr_<รหัสหลักสูตร>.csv จาก ocr_sheet.py
  ได้ไฟล์ <out_dir>/ผลเทียบ_OCR_<รหัสหลักสูตร>.xlsx ต่อหลักสูตร
"""
import csv
import os
import sys
import tempfile

from openpyxl import load_workbook

import fill_template


def sheet_rows(ws):
    header = [c.value for c in ws[1]]
    for row in ws.iter_rows(min_row=2, values_only=True):
        if any(v not in (None, "") for v in row):
            yield {h: ("" if v is None else str(v)) for h, v in zip(header, row) if h}


def write_csv(path, rows):
    rows = list(rows)
    if not rows:
        return None
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    return path


def main(template, system_xlsx, ocr_dir, out_dir):
    wb = load_workbook(system_xlsx, data_only=True)
    q1 = list(sheet_rows(wb["Q1"]))
    q2 = list(sheet_rows(wb["Q2"]))
    os.makedirs(out_dir, exist_ok=True)
    tmp = tempfile.mkdtemp()
    for name in sorted(os.listdir(ocr_dir)):
        if not (name.startswith("ocr_") and name.endswith(".csv")):
            continue
        code = name[4:-4]
        course = [r for r in q1 if r.get("course_code") == code]
        people = [r for r in q2 if r.get("course_code") == code]
        for i, r in enumerate(people, 1):
            r["seq"] = str(i)
        course_csv = write_csv(os.path.join(tmp, f"q1_{code}.csv"), course)
        list_csv = write_csv(os.path.join(tmp, f"q2_{code}.csv"), people)
        out = os.path.join(out_dir, f"ผลเทียบ_OCR_{code}.xlsx")
        argv = [template, out, "--ocr", os.path.join(ocr_dir, name)]
        if course_csv:
            argv += ["--course", course_csv]
        if list_csv:
            argv += ["--list", list_csv]
        sys.argv = ["fill_template.py"] + argv
        fill_template.main()
        print(f"  {code}: หลักสูตร {len(course)} แถว, รายชื่อระบบ {len(people)} คน")


if __name__ == "__main__":
    main(*sys.argv[1:5])
