"""ใส่ผล OCR และข้อมูลระบบ ลงใน CPD_OCR_compare_template.xlsx

ใช้:
  python fill_template.py <template.xlsx> <out.xlsx> --ocr ocr.csv [--course q1.csv] [--list q2.csv]

  ocr.csv    ผลจาก ocr_sheet.py
  q1.csv     ผล Q1 ใน query_pending_acc.sql (export เป็น CSV พร้อมหัวคอลัมน์)
  q2.csv     ผล Q2 ใน query_pending_acc.sql (export เป็น CSV พร้อมหัวคอลัมน์)
"""
import argparse
import csv

from openpyxl import load_workbook

NUMBER_COLUMNS = {"seq", "pending_id", "acc_min", "ethics_min", "other_min", "status",
                  "approved_acc_min", "approved_ethics_min", "approved_other_min",
                  "ลำดับบนใบ", "หน้า"}
DECIMAL_COLUMNS = {"คะแนนลายเซ็นเช้า-บ่ายเหมือนกัน (0-1)", "ความมั่นใจ OCR (0-1)"}


def read_csv(path):
    for encoding in ("utf-8-sig", "cp874"):
        try:
            with open(path, encoding=encoding) as f:
                return list(csv.DictReader(f))
        except UnicodeDecodeError:
            continue
    raise ValueError(f"อ่าน {path} ไม่ได้ (ไม่ใช่ UTF-8 หรือ TIS-620)")


def to_cell(header, value):
    """ตัวเลขชั่วโมง/สถานะให้เป็นตัวเลข ส่วนเลขบัตรเก็บเป็นข้อความ (กันเลข 0 หน้าหาย)"""
    if value is None or value == "" or value.upper() == "NULL":
        return None
    if header in NUMBER_COLUMNS:
        try:
            return int(float(value))
        except ValueError:
            return value
    if header in DECIMAL_COLUMNS:
        try:
            return float(value)
        except ValueError:
            return value
    return value


def paste(ws, rows, first_row=2):
    """วางตามชื่อหัวคอลัมน์ในแถว 1 ของชีต คอลัมน์ที่ไม่มีในชีตจะถูกข้าม"""
    headers = {ws.cell(1, c).value: c for c in range(1, ws.max_column + 1) if ws.cell(1, c).value}
    for i, row in enumerate(rows):
        for name, value in row.items():
            col = headers.get(name)
            if col:
                ws.cell(first_row + i, col, to_cell(name, value))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("template")
    parser.add_argument("out")
    parser.add_argument("--ocr", required=True)
    parser.add_argument("--course")
    parser.add_argument("--list")
    args = parser.parse_args()

    wb = load_workbook(args.template)
    ocr_rows = read_csv(args.ocr)
    paste(wb["3_ผล_OCR"], ocr_rows)
    if args.course:
        paste(wb["1_หลักสูตร_ระบบ"], read_csv(args.course)[:1])
    if args.list:
        paste(wb["2_รายชื่อ_ระบบ"], read_csv(args.list))
    wb.save(args.out)
    print("saved", args.out, "ocr rows", len(ocr_rows))


if __name__ == "__main__":
    main()
