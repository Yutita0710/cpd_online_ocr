"""Build the comparison workbook: PDF result | system data (paste) | compare."""
import csv
import sys
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.worksheet.datavalidation import DataValidation

NAMES = """วรรณพา ภวเวช|สุธาสินี อุไรรัตน์|จิราภรณ์ นิยม|อพัชชา พัฒนาอนุกูล|ศิรินันท์ เจียรสมบูรณ์|วัลภา พินิจลิขิตศักดิ์|สุรเดช สุภาพันธ์|เนตรนภา อดิศรพันธ์กุล|ธัญญ์ภัสร์ แสงบำรุงทรัพย์|ปัณณ์มณี สุทธิวาทนฤพุติ|สุภาพร ย้องเกี๊ยด|นุชนารถ บุญรอด|ณัฐกุล เหล่าลดา|นภสร สันหพาณิชย์|คุณานนต์ วรรณะพาหุณ|เพ็ญพักณ์ มานะชีพ|ณัฐพร ศิริธรรมปิติ|วรรษมน โค้วตระกูล|ดวงกมล โพธิ์ทอง|จุฬารัตน์ พิศวง|ธารารัตน์ นกรู้รัก|วิภาพร ประยูรศิริ|พรพิลัย ชาญการ|กมลพรรณ พูลเพิ่ม|สุวิมล บุญยิ่ง|วาสนา ศิริสมบูรณวุฒิ|รจนา กลิ่นทอง|ปัทมา นนทกานันท์|ลาวัลย์ รัตนคำ|กมลวรรณ ผลนิคม|ลักขณา จันทร์แก้ว|นงลักษณ์ เกตุนาค|จิตรากรณ์ รักดี|จุฑารัตน์ เรืองศิลป์ประเสริฐ|พรปวีณ์ เดชะศิริ|ธัญลักษณ์ ศรีทอง|ลลิตา ชูสังข์|กาญจนา เผือกพูลผล|ศิรดา จิระธนานันต์|นันทิกานต์ อุ้ยเพ็ชร|ณัฐวรรณ รีเปลี่ยนวิติ|ธัญญารัตน์ ชุนเจริญชัย|ณิฉาภัทร มีนุ่น|นภาวรรณ ทรัพย์แก้ว|จิรัชญา ผินภักดี|ปนัดดา อมรภูวดล|สุนิดา ชลธารสฤษฏ์|นฤภร เกตุแก้ว|สู่ขวัญอมร สีห์ธนกาญจน์|รัตนา บุบผา|คลนภัส วีระนนท์|เพิ่มศักดิ์ ภาคอรรถ|เปรมทหัย ดิษย์นันทิพัฒน์|จีรนันท์ หนองหาร|นลินี ก่อคุณากร|ขวัญดา รักษ์ธรรมกิจ|แก้วกาญจน์ หงอสกุล|กษิติศ นิลกำแหง|สะกระ บุณชัยล้อดี|ปลามี เสื่อเพิธร์|วุฒิพัฒน์ ปยะนวัน""".split("|")

PRINTED_NO_COUNT = {46, 47, 51, 52, 56, 57, 58}          # ใบระบุ "ไม่นับชั่วโมง"
CPD_CROSSED = {2, 7, 20, 46, 47, 51, 52, 53, 54, 56, 57, 58, 59}
VERDICT_TH = {"match": "ตรงกัน", "review": "ให้คนตรวจ", "review_low": "ให้คนตรวจ (คะแนนต่ำ)",
              "no_signature": "ไม่มีลายเซ็น"}
SIG_TH = {"present": "มี", "blank": "ไม่มี", "line_only": "ไม่มี (เส้นขีด)"}

HEAD = Font(bold=True, color="FFFFFF")
HFILL = PatternFill("solid", fgColor="1F4E78")
INFILL = PatternFill("solid", fgColor="FFF2CC")   # cells a person types/pastes
thin = Side(style="thin")
BORDER = Border(left=thin, right=thin, top=thin, bottom=thin)


def header(ws, row, titles, widths):
    ws.append(titles)
    for c in ws[row]:
        c.font, c.fill, c.border = HEAD, HFILL, BORDER
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for i, w in enumerate(widths):
        ws.column_dimensions[chr(65 + i)].width = w
    ws.freeze_panes = f"A{row + 1}"


def main(result_csv, out_xlsx):
    res = list(csv.DictReader(open(result_csv, encoding="utf-8-sig")))
    wb = Workbook()

    # Sheet 1: what the script read from the PDF (same columns as the paper form)
    ws = wb.active
    ws.title = "ผลจาก PDF"
    header(ws, 1, ["ลำดับ", "คำนำหน้า", "ชื่อ", "สกุล", "CPD ถูกขีดฆ่า", "ลายเซ็นเช้า", "ลายเซ็นบ่าย",
                   "คะแนนเทียบเช้า-บ่าย", "ผลเทียบลายเซ็น", "คล้ายลายเซ็นของลำดับ",
                   "เลขผู้ทำบัญชี (กรอก/OCR)", "CPA", "สถานะชั่วโมงจากเครื่อง",
                   "ผลตรวจโดยคน (นับ/ไม่นับ)", "หมายเหตุ"],
           [8, 10, 18, 26, 12, 14, 14, 14, 22, 16, 22, 12, 22, 20, 36])
    for i, r in enumerate(res, 1):
        full = NAMES[i - 1].split(" ", 1) if i <= len(NAMES) else ["", ""]
        if r["verdict"] == "no_signature" and i > len(NAMES):
            continue  # empty rows at the end of the form
        v = r["verdict"]
        if v == "no_signature" or i in PRINTED_NO_COUNT:
            status = "ไม่นับชม."
        elif v == "match":
            status = "นับ 7 ชม."
        else:
            status = "รอคนตรวจ"
        note = "CPD ถูกขีดฆ่า" if i in CPD_CROSSED else ""
        if i in PRINTED_NO_COUNT:
            note = (note + " / " if note else "") + "ใบระบุ ไม่นับชั่วโมง"
        ws.append([i, "คุณ", full[0], full[1], "ใช่" if i in CPD_CROSSED else "",
                   SIG_TH.get(r["am"], r["am"]), SIG_TH.get(r["pm"], r["pm"]),
                   float(r["score"]) if r["score"] else None, VERDICT_TH[v],
                   r["similar_to"].strip(), "", "", status, "", note])
        row = ws.max_row
        for c in ws[row]:
            c.border = BORDER
        for col in "KLN":
            ws[f"{col}{row}"].fill = INFILL
    dv = DataValidation(type="list", formula1='"นับ,ไม่นับ"', allow_blank=True)
    ws.add_data_validation(dv)
    dv.add(f"N2:N{ws.max_row}")
    n_rows = ws.max_row

    # Sheet 2: paste data copied from the web system here
    s2 = wb.create_sheet("ข้อมูลจากระบบ")
    header(s2, 1, ["คีย์ (อัตโนมัติ)", "ชื่อ", "สกุล", "เลขผู้ทำบัญชี", "สถานะนับชั่วโมงในระบบ (นับ/ไม่นับ)"],
           [30, 18, 26, 22, 30])
    for r in range(2, 202):
        s2[f"A{r}"] = f'=IF(B{r}="","",TRIM(B{r})&" "&TRIM(C{r}))'
        for col in "BCDE":
            s2[f"{col}{r}"].fill = INFILL
            s2[f"{col}{r}"].border = BORDER
    s2["G1"] = "วางข้อมูลจากหน้า cpd_submit_acc_pending ของหลักสูตร 69-06-001-1155-01 ลงในช่องสีเหลือง (ปรับคอลัมน์ได้ตามหน้าจอจริง)"

    # Sheet 3: compare PDF vs system
    s3 = wb.create_sheet("เทียบผล")
    header(s3, 1, ["ลำดับ", "ชื่อ-สกุล", "สถานะตาม PDF", "สถานะในระบบ", "ผลเทียบ"], [8, 36, 24, 24, 18])
    for r in range(2, n_rows + 1):
        s3[f"A{r}"] = f"='ผลจาก PDF'!A{r}"
        s3[f"B{r}"] = f"=TRIM('ผลจาก PDF'!C{r})&\" \"&TRIM('ผลจาก PDF'!D{r})"
        s3[f"C{r}"] = (f"=IF('ผลจาก PDF'!N{r}<>\"\",'ผลจาก PDF'!N{r},"
                       f"IF('ผลจาก PDF'!M{r}=\"นับ 7 ชม.\",\"นับ\","
                       f"IF('ผลจาก PDF'!M{r}=\"ไม่นับชม.\",\"ไม่นับ\",\"รอคนตรวจ\")))")
        s3[f"D{r}"] = f"=IFERROR(VLOOKUP(B{r},'ข้อมูลจากระบบ'!A:E,5,FALSE),\"ไม่พบในระบบ\")"
        s3[f"E{r}"] = (f"=IF(C{r}=\"รอคนตรวจ\",\"รอคนตรวจ\",IF(D{r}=\"ไม่พบในระบบ\",\"ไม่พบในระบบ\","
                       f"IF(C{r}=D{r},\"ตรงกัน\",\"ไม่ตรง\")))")
        for c in s3[r]:
            c.border = BORDER
    from openpyxl.formatting.rule import CellIsRule
    rng = f"E2:E{n_rows}"
    s3.conditional_formatting.add(rng, CellIsRule(operator="equal", formula=['"ตรงกัน"'],
                                  fill=PatternFill("solid", bgColor="C6EFCE")))
    s3.conditional_formatting.add(rng, CellIsRule(operator="equal", formula=['"ไม่ตรง"'],
                                  fill=PatternFill("solid", bgColor="FFC7CE")))
    s3.conditional_formatting.add(rng, CellIsRule(operator="equal", formula=['"ไม่พบในระบบ"'],
                                  fill=PatternFill("solid", bgColor="FFEB9C")))
    wb.save(out_xlsx)
    print("saved", out_xlsx, "rows", n_rows - 1)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])

