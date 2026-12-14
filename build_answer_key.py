"""สร้างไฟล์ Excel "เฉลย" ให้เจ้าหน้าที่กรอกค่าที่ถูกของใบลงทะเบียน

  python build_answer_key.py <out.xlsx> <file1.pdf> [file2.pdf ...]

แต่ละไฟล์ PDF = 1 ชีต ช่องเฉลยใส่ผล OCR ไว้ก่อน เจ้าหน้าที่แก้เฉพาะช่องที่ผิด
แล้วใส่ "ใช่" ในช่อง ตรวจแล้ว  แถวที่ OCR ไม่เห็นให้เพิ่มต่อท้าย (ใส่หน้า + ค่าที่ถูก)
ใช้คู่กับ score_answers.py เพื่อวัดความแม่นทุกครั้งที่แก้ ocr_sheet.py

ไฟล์ที่ได้มีเลขบัตรประชาชน เก็บในเครื่องเท่านั้น ห้ามส่งออก
"""
import os
import sys

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

import ocr_sheet

OCR_COLS = ["หน้า", "ลำดับบนใบ", "เลขบัตร (OCR)", "ชื่อ (OCR)", "สกุล (OCR)",
            "ลายเซ็นเช้า (OCR)", "ลายเซ็นบ่าย (OCR)"]
ANSWER_COLS = ["เลขบัตร (เฉลย)", "ชื่อ (เฉลย)", "สกุล (เฉลย)", "เช้า (เฉลย)", "บ่าย (เฉลย)",
               "เซ็นแทน / ลายเซ็นไม่เหมือน", "ลายมือ", "ตรวจแล้ว", "หมายเหตุ"]
GRAY = PatternFill("solid", fgColor="F3F4F6")
YELLOW = PatternFill("solid", fgColor="FFF7D6")
HEAD = PatternFill("solid", fgColor="C2DCFF")


def sheet_name(pdf, used):
    base = os.path.splitext(os.path.basename(pdf))[0].replace("file_ref_", "")[:28]
    name, n = base, 2
    while name in used:
        name, n = f"{base[:25]}_{n}", n + 1
    used.add(name)
    return name


def add_guide(wb, files):
    ws = wb.active
    ws.title = "วิธีกรอก"
    lines = [
        "วิธีกรอกเฉลย (ไฟล์นี้มีเลขบัตรประชาชน เก็บในเครื่องเท่านั้น)",
        "1. เปิด PDF คู่กับชีตของไฟล์นั้น",
        "2. ช่องสีเหลืองใส่ผล OCR ไว้แล้ว แก้เฉพาะช่องที่ผิดให้ตรงกับใบ (ชื่อไม่ต้องมีคำนำหน้า)",
        "3. เช้า / บ่าย: มี หรือ ไม่มี ลายเซ็น",
        "4. เซ็นแทน / ลายเซ็นไม่เหมือน: ใส่ ใช่ ถ้าลายเซ็นเช้า-บ่ายไม่ใช่คนเดียวกัน",
        "5. ลายมือ: ใส่ ใช่ ถ้าแถวนั้นเขียนด้วยลายมือ",
        "6. ตรวจแล้ว: ใส่ ใช่ ทุกแถวที่ตรวจเสร็จ (แถวที่ไม่ได้ใส่ จะไม่ถูกนับคะแนน)",
        "7. แถวที่มีในใบแต่ OCR ไม่เห็น: เพิ่มแถวใหม่ต่อท้าย ใส่หน้า และค่าที่ถูก",
        "8. แถวที่ OCR สร้างขึ้นเอง (ไม่มีในใบ): ใส่ ไม่มีในใบ ในช่องหมายเหตุ",
        "",
        "ไฟล์ PDF ที่ใช้ (score_answers.py อ่านจากตารางนี้)",
    ]
    for i, text in enumerate(lines, 1):
        ws.cell(row=i, column=1, value=text)
    ws["A1"].font = Font(bold=True, size=14)
    start = len(lines) + 1
    ws.cell(row=start, column=1, value="ชีต").font = Font(bold=True)
    ws.cell(row=start, column=2, value="ไฟล์ PDF").font = Font(bold=True)
    for i, (name, pdf) in enumerate(files, start + 1):
        ws.cell(row=i, column=1, value=name)
        ws.cell(row=i, column=2, value=os.path.abspath(pdf))
    ws.column_dimensions["A"].width = 30
    ws.column_dimensions["B"].width = 120


def add_sheet(wb, name, rows):
    ws = wb.create_sheet(name)
    headers = OCR_COLS + ANSWER_COLS
    for col, title in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col, value=title)
        cell.fill = HEAD
        cell.font = Font(bold=True)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for r, row in enumerate(rows, 2):
        values = [row[c] for c in OCR_COLS] + [
            row["เลขบัตร (OCR)"],
            ocr_sheet.strip_prefix(row["ชื่อ (OCR)"]),
            row["สกุล (OCR)"],
            row["ลายเซ็นเช้า (OCR)"],
            row["ลายเซ็นบ่าย (OCR)"],
            "", "", "", "",
        ]
        for col, value in enumerate(values, 1):
            cell = ws.cell(row=r, column=col, value=value)
            cell.fill = GRAY if col <= len(OCR_COLS) else YELLOW
            if col in (3, len(OCR_COLS) + 1):
                cell.number_format = "@"  # เลขบัตรเป็นข้อความ ไม่ให้ Excel ตัดเป็น 3.1E+12
    last = max(len(rows) + 1, 2) + 200  # เผื่อแถวที่เพิ่มเอง
    have = DataValidation(type="list", formula1='"มี,ไม่มี"', allow_blank=True)
    yes = DataValidation(type="list", formula1='"ใช่"', allow_blank=True)
    ws.add_data_validation(have)
    ws.add_data_validation(yes)
    base = len(OCR_COLS)
    have.add(f"{ws.cell(row=2, column=base + 4).column_letter}2:{ws.cell(row=2, column=base + 5).column_letter}{last}")
    for offset in (6, 7, 8):
        letter = ws.cell(row=2, column=base + offset).column_letter
        yes.add(f"{letter}2:{letter}{last}")
    widths = [6, 8, 16, 16, 18, 10, 10, 16, 16, 18, 10, 10, 14, 8, 10, 24]
    for col, width in enumerate(widths, 1):
        ws.column_dimensions[ws.cell(row=1, column=col).column_letter].width = width
    ws.freeze_panes = "C2"


def main(out_path, pdfs):
    ocr = ocr_sheet.load_ocr()
    wb = Workbook()
    used, files = set(), []
    sheets = []
    for pdf in pdfs:
        print("OCR", pdf)
        rows = ocr_sheet.process_pdf(pdf, None, ocr)
        name = sheet_name(pdf, used)
        files.append((name, pdf))
        sheets.append((name, rows))
    add_guide(wb, files)
    for name, rows in sheets:
        add_sheet(wb, name, rows)
    wb.save(out_path)
    print("saved", out_path)


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(1)
    main(sys.argv[1], sys.argv[2:])
