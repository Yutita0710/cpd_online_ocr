"""สร้าง Excel template เทียบ ผล OCR กับข้อมูลในระบบ (cpd_submit_acc_pending)

ชีต
  0_วิธีใช้        ขั้นตอนใช้งาน
  1_หลักสูตร_ระบบ  วางผล Q1 (query_pending_acc.sql)
  1_หลักสูตร_เทียบ  เทียบหัวเอกสาร: ค่าในระบบ / ค่า OCR / ค่าที่ถูก
  2_รายชื่อ_ระบบ    วางผล Q2 (รายชื่อที่หน่วยงานนำส่ง)
  3_ผล_OCR         วางผล OCR + คนกรอกค่าที่ถูก (ใช้วัดความแม่นยำ)
  4_เทียบรายคน      จับคู่ OCR กับระบบ แล้วให้ผล เขียว/เหลือง/แดง
  5_สรุป            ความแม่นยำ OCR และความแม่นยำของผลเครื่อง

ใช้: python build_compare_template.py <out.xlsx>
"""
import sys

from openpyxl import Workbook
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

ROWS = 1000  # รองรับได้กี่แถวต่อหลักสูตร

HEAD_FONT = Font(bold=True, color="FFFFFF")
HEAD_FILL = PatternFill("solid", fgColor="1F4E78")
CALC_FILL = PatternFill("solid", fgColor="DDEBF7")   # ช่องสูตร (ห้ามแก้)
INPUT_FILL = PatternFill("solid", fgColor="FFF2CC")  # ช่องวาง/กรอก
TRUTH_FILL = PatternFill("solid", fgColor="E2EFDA")  # ช่องคนกรอกค่าที่ถูก
THIN = Side(style="thin", color="999999")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)

GREEN = PatternFill("solid", bgColor="C6EFCE")
YELLOW = PatternFill("solid", bgColor="FFEB9C")
RED = PatternFill("solid", bgColor="FFC7CE")

SYS = "'2_รายชื่อ_ระบบ'"
OCR = "'3_ผล_OCR'"
CMP = "'4_เทียบรายคน'"
CRS = "'1_หลักสูตร_ระบบ'"
SUM = "'5_สรุป'"


def write_header(ws, titles, widths, fills=None):
    for i, title in enumerate(titles, 1):
        cell = ws.cell(row=1, column=i, value=title)
        cell.font = HEAD_FONT
        cell.fill = HEAD_FILL
        cell.border = BORDER
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(i)].width = widths[i - 1]
    ws.row_dimensions[1].height = 36
    ws.freeze_panes = "A2"


def paint(ws, col_letters, fill, first=2, last=ROWS + 1):
    for col in col_letters:
        for r in range(first, last + 1):
            ws[f"{col}{r}"].fill = fill
            ws[f"{col}{r}"].border = BORDER


def clean_text(ref):
    """ตัดช่องว่าง จุด และรวม ํา เป็น ำ (OCR มักแยกสระอำ)"""
    return (f'SUBSTITUTE(SUBSTITUTE(SUBSTITUTE(SUBSTITUTE(TRIM({ref})," ",""),".",""),'
            f'CHAR(160),""),"ํา","ำ")')


def clean_first_name(ref):
    """เหมือน clean_text แต่ตัดคำนำหน้า นางสาว / น.ส. / นาย / นาง / คุณ ออกด้วย"""
    t = clean_text(ref)
    return (f'IF(LEFT({t},6)="นางสาว",MID({t},7,200),'
            f'IF(LEFT(TRIM({ref}),4)="น.ส.",MID({t},3,200),'
            f'IF(OR(LEFT({t},3)="นาย",LEFT({t},3)="นาง",LEFT({t},3)="คุณ"),MID({t},4,200),{t})))')


def clean_id(ref):
    return f'SUBSTITUTE(SUBSTITUTE(SUBSTITUTE(TRIM({ref}),"-","")," ",""),CHAR(160),"")'


def checksum_formula(ref):
    """ตรวจหลักสุดท้ายของเลขบัตร 13 หลัก"""
    return (f'=IF({ref}="","",IF(LEN({ref})<>13,"ไม่ใช่ 13 หลัก",'
            f'IFERROR(IF(MOD(11-MOD(SUMPRODUCT(--MID({ref},ROW($1:$12),1),14-ROW($1:$12)),11),10)'
            f'=--RIGHT({ref},1),"ผ่าน","ไม่ผ่าน"),"มีตัวอักษร")))')


def build_howto(wb):
    ws = wb.active
    ws.title = "0_วิธีใช้"
    ws.column_dimensions["A"].width = 6
    ws.column_dimensions["B"].width = 110
    lines = [
        ("", "Template เทียบผล OCR กับข้อมูลในระบบ CPD (ผู้ทำบัญชี)"),
        ("", ""),
        ("1", "แก้รหัสหลักสูตรใน cpd_proto/query_pending_acc.sql แล้วรัน Q1 และ Q2 (SELECT อย่างเดียว)"),
        ("2", "วางผล Q1 ในชีต 1_หลักสูตร_ระบบ แถว 2 (ช่องเหลือง)"),
        ("3", "วางผล Q2 ในชีต 2_รายชื่อ_ระบบ ตั้งแต่ A2 (ช่องเหลือง) ห้ามวางทับช่องฟ้า"),
        ("4", "วางผล OCR ในชีต 3_ผล_OCR คอลัมน์ A-I (ช่องเหลือง) ลายเซ็นใส่ มี / ไม่มี"),
        ("5", "เจ้าหน้าที่กรอกค่าที่ถูกจากใบจริงในคอลัมน์ J-N (ช่องเขียว) ใช้วัดความแม่นยำ OCR"),
        ("6", "ชีต 1_หลักสูตร_เทียบ: วางค่า OCR หัวเอกสาร และกรอกค่าที่ถูก"),
        ("7", "ชีต 4_เทียบรายคน: เครื่องให้ผล เขียว/เหลือง/แดง เจ้าหน้าที่เลือกผลจริงในคอลัมน์ S"),
        ("8", "ดูผลรวมในชีต 5_สรุป ปรับเกณฑ์ความมั่นใจได้ที่ B4 และ B5"),
        ("", ""),
        ("", "สีช่อง: เหลือง = วางข้อมูล, เขียว = คนกรอกค่าที่ถูก, ฟ้า = สูตร (ห้ามแก้)"),
        ("", "ชั่วโมงในระบบเก็บเป็นนาที (หน้าเว็บหาร 60): Subj1 = การบัญชี, Ethics = จรรยาบรรณ, Subj2 = อื่นๆ"),
        ("", "สถานะในระบบ: 4 = รอตรวจ, 1 = ไม่ผ่านการตรวจสอบ, 2 = รอนำเข้าระบบ"),
        ("", "การจับคู่: ใช้เลขบัตรก่อน ถ้าไม่พบจึงใช้ชื่อ+สกุล (ตัดคำนำหน้า ช่องว่าง จุด)"),
        ("", "ผลเครื่อง เขียว = เลขบัตร ชื่อ สกุล ชั่วโมง ตรงหมด ลายเซ็นครบ และคะแนนผ่านเกณฑ์"),
        ("", "ผลเครื่อง แดง = ไม่พบในระบบ หรือลายเซ็นไม่ครบ   เหลือง = อย่างอื่นทั้งหมด (ให้คนตรวจ)"),
        ("", ""),
        ("", "ข้อมูลมีเลขบัตรประชาชน: เก็บไฟล์ในเครื่ององค์กรเท่านั้น ห้ามส่งต่อภายนอก"),
    ]
    for i, (a, b) in enumerate(lines, 1):
        ws[f"A{i}"] = a
        ws[f"B{i}"] = b
    ws["B1"].font = Font(bold=True, size=14)
    ws["B19"].font = Font(bold=True, color="C00000")


def build_course_system(wb):
    ws = wb.create_sheet("1_หลักสูตร_ระบบ")
    titles = ["institution_code", "institution_name", "course_code", "course_name", "approved_date",
              "schedule", "schedule_time", "course_last_date", "location", "speaker", "speaker_all",
              "course_type", "approved_acc_min", "approved_ethics_min", "approved_other_min",
              "ชั่วโมงอนุมัติรวม (นาที)"]
    write_header(ws, titles, [12, 30, 20, 40, 14, 20, 16, 14, 30, 24, 30, 14, 12, 12, 12, 14])
    paint(ws, [get_column_letter(i) for i in range(1, 16)], INPUT_FILL, 2, 2)
    ws["P2"] = '=IF(C2="","",N(M2)+N(N2)+N(O2))'
    ws["P2"].fill = CALC_FILL


def build_course_compare(wb):
    ws = wb.create_sheet("1_หลักสูตร_เทียบ")
    write_header(ws, ["หัวข้อ", "ค่าในระบบ", "ค่าจาก OCR (วาง)", "ค่าที่ถูก (คนกรอก)",
                      "OCR ถูกไหม", "ใบ ตรงกับระบบไหม"], [22, 40, 40, 40, 14, 16])
    fields = [
        ("รหัสหลักสูตร", f"={CRS}!C2"),
        ("ชื่อหลักสูตร", f"={CRS}!D2"),
        ("วันที่อบรม", f"={CRS}!F2"),
        ("เวลาอบรม", f"={CRS}!G2"),
        ("วิทยากร", f'=IF({CRS}!K2<>"",{CRS}!K2,{CRS}!J2)'),
        ("สถานที่ / โปรแกรม", f"={CRS}!I2"),
        ("ชม. การบัญชี (นาที)", f"={CRS}!M2"),
        ("ชม. จรรยาบรรณ (นาที)", f"={CRS}!N2"),
        ("ชม. อื่นๆ (นาที)", f"={CRS}!O2"),
    ]
    for i, (label, formula) in enumerate(fields, 2):
        ws[f"A{i}"] = label
        ws[f"B{i}"] = formula
        ws[f"E{i}"] = f'=IF(OR(C{i}="",D{i}=""),"",IF({clean_text(f"C{i}")}={clean_text(f"D{i}")},"ถูก","ผิด"))'
        ws[f"F{i}"] = (f'=IF(D{i}="","",IF({clean_text(f"B{i}")}={clean_text(f"D{i}")},'
                       f'"ตรง","ไม่ตรง (เจ้าหน้าที่ติดตาม)"))')
        for col in "ABEF":
            ws[f"{col}{i}"].fill = CALC_FILL
            ws[f"{col}{i}"].border = BORDER
        ws[f"C{i}"].fill = INPUT_FILL
        ws[f"D{i}"].fill = TRUTH_FILL
        ws[f"C{i}"].border = ws[f"D{i}"].border = BORDER
    ws["A12"] = "หมายเหตุ: วันที่ในระบบเป็น ค.ศ. ส่วนใบมักเป็น พ.ศ. ให้กรอกค่าที่ถูกในรูปแบบเดียวกับระบบ"
    add_result_colors(ws, "E2:E10", {"ถูก": GREEN, "ผิด": RED})
    add_result_colors(ws, "F2:F10", {"ตรง": GREEN, "ไม่ตรง (เจ้าหน้าที่ติดตาม)": RED})


def build_system_list(wb):
    ws = wb.create_sheet("2_รายชื่อ_ระบบ")
    titles = ["seq", "pending_id", "id_no", "first_name", "middle_name", "last_name",
              "acc_min", "ethics_min", "other_min", "status", "pending_remark", "extra_remark", "",
              "เลขบัตร (ล้าง)", "ชื่อ (ล้าง)", "สกุล (ล้าง)", "คีย์ชื่อ-สกุล", "ชม.รวม (นาที)",
              "ชม. บัญชี / จรรยาฯ / อื่นๆ", "สถานะ", "ชม. ตรงที่อนุมัติ", "พบในผล OCR"]
    write_header(ws, titles, [6, 10, 16, 16, 12, 18, 9, 9, 9, 8, 28, 20, 2,
                              16, 16, 18, 26, 10, 20, 18, 14, 12])
    paint(ws, list("ABCDEFGHIJKL"), INPUT_FILL)
    for r in range(2, ROWS + 2):
        blank = f'C{r}&D{r}&F{r}=""'
        ws[f"N{r}"] = f'=IF({blank},"",{clean_id(f"C{r}")})'
        # ชื่อในระบบไม่มีคำนำหน้า จึงไม่ตัด (ถ้าตัด "คุณานนต์" จะเหลือ "านนต์")
        ws[f"O{r}"] = f'=IF({blank},"",{clean_text(f"D{r}")})'
        ws[f"P{r}"] = f'=IF({blank},"",{clean_text(f"F{r}")})'
        ws[f"Q{r}"] = f'=IF({blank},"",O{r}&"|"&P{r})'
        ws[f"R{r}"] = f'=IF({blank},"",N(G{r})+N(H{r})+N(I{r}))'
        ws[f"S{r}"] = (f'=IF({blank},"",INT(N(G{r})/60)&":"&TEXT(MOD(N(G{r}),60),"00")&" / "'
                       f'&INT(N(H{r})/60)&":"&TEXT(MOD(N(H{r}),60),"00")&" / "'
                       f'&INT(N(I{r})/60)&":"&TEXT(MOD(N(I{r}),60),"00"))')
        ws[f"T{r}"] = (f'=IF({blank},"",IF(J{r}=4,"รอตรวจ",IF(J{r}=1,"ไม่ผ่านการตรวจสอบ",'
                       f'IF(J{r}=2,"รอนำเข้าระบบ",J{r}))))')
        ws[f"U{r}"] = (f'=IF(OR({blank},{CRS}!$C$2=""),"",IF(AND(N(G{r})=N({CRS}!$M$2),'
                       f'N(H{r})=N({CRS}!$N$2),N(I{r})=N({CRS}!$O$2)),"ตรง","ไม่ตรง"))')
        ws[f"V{r}"] = (f'=IF({blank},"",IF(OR(AND(N{r}<>"",COUNTIF({CMP}!$K:$K,N{r})>0),'
                       f'COUNTIF({CMP}!$L:$L,Q{r})>0),"พบ","ไม่พบในใบ"))')
    paint(ws, list("NOPQRSTUV"), CALC_FILL)
    add_result_colors(ws, f"U2:U{ROWS + 1}", {"ตรง": GREEN, "ไม่ตรง": RED})
    add_result_colors(ws, f"V2:V{ROWS + 1}", {"พบ": GREEN, "ไม่พบในใบ": RED})


def build_ocr(wb):
    ws = wb.create_sheet("3_ผล_OCR")
    titles = ["ลำดับบนใบ", "หน้า", "เลขบัตร (OCR)", "ชื่อ (OCR)", "สกุล (OCR)",
              "ลายเซ็นเช้า (OCR)", "ลายเซ็นบ่าย (OCR)", "คะแนนลายเซ็นเช้า-บ่ายเหมือนกัน (0-1)",
              "ความมั่นใจ OCR (0-1)",
              "เลขบัตร (จริง)", "ชื่อ (จริง)", "สกุล (จริง)", "ลายเซ็นเช้า (จริง)", "ลายเซ็นบ่าย (จริง)",
              "หมายเหตุ", "",
              "เลขบัตร (ล้าง)", "ชื่อ (ล้าง)", "สกุล (ล้าง)", "คีย์ชื่อ-สกุล", "ตรวจหลักเลขบัตร",
              "เลขบัตร OCR ถูก", "ชื่อ OCR ถูก", "สกุล OCR ถูก", "เช้า OCR ถูก", "บ่าย OCR ถูก",
              "ชื่อ (ล้าง ไม่ตัดคำนำหน้า)", "คีย์ (ไม่ตัดคำนำหน้า)"]
    write_header(ws, titles, [8, 6, 16, 16, 18, 10, 10, 14, 12,
                              16, 16, 18, 10, 10, 24, 2,
                              16, 16, 18, 26, 14, 10, 10, 10, 10, 10, 16, 26])
    paint(ws, list("ABCDEFGHI"), INPUT_FILL)
    paint(ws, list("JKLMNO"), TRUTH_FILL)
    sig = DataValidation(type="list", formula1='"มี,ไม่มี"', allow_blank=True)
    ws.add_data_validation(sig)
    sig.add(f"F2:G{ROWS + 1}")
    sig.add(f"M2:N{ROWS + 1}")

    def ok(ocr_expr, truth_ref, truth_expr):
        return f'=IF({truth_ref}="","",IF({ocr_expr}={truth_expr},"ถูก","ผิด"))'

    for r in range(2, ROWS + 2):
        blank = f'C{r}&D{r}&E{r}=""'
        ws[f"Q{r}"] = f'=IF({blank},"",{clean_id(f"C{r}")})'
        ws[f"R{r}"] = f'=IF({blank},"",{clean_first_name(f"D{r}")})'
        ws[f"S{r}"] = f'=IF({blank},"",{clean_text(f"E{r}")})'
        ws[f"T{r}"] = f'=IF({blank},"",R{r}&"|"&S{r})'
        ws[f"U{r}"] = checksum_formula(f"Q{r}")
        ws[f"V{r}"] = ok(f"Q{r}", f"J{r}", clean_id(f"J{r}"))
        # ชื่อถูก ถ้าตรงแบบตัดคำนำหน้า หรือแบบไม่ตัด (ชื่อที่ขึ้นต้นด้วย "คุณ" เช่น คุณานนต์)
        ws[f"W{r}"] = (f'=IF(K{r}="","",IF(OR(R{r}={clean_first_name(f"K{r}")},'
                       f'AA{r}={clean_text(f"K{r}")}),"ถูก","ผิด"))')
        ws[f"AA{r}"] = f'=IF({blank},"",{clean_text(f"D{r}")})'
        ws[f"AB{r}"] = f'=IF({blank},"",AA{r}&"|"&S{r})'
        ws[f"X{r}"] = ok(f"S{r}", f"L{r}", clean_text(f"L{r}"))
        ws[f"Y{r}"] = ok(f"F{r}", f"M{r}", f"M{r}")
        ws[f"Z{r}"] = ok(f"G{r}", f"N{r}", f"N{r}")
    paint(ws, list("QRSTUVWXYZ") + ["AA", "AB"], CALC_FILL)
    add_result_colors(ws, f"V2:Z{ROWS + 1}", {"ถูก": GREEN, "ผิด": RED})
    add_result_colors(ws, f"U2:U{ROWS + 1}", {"ผ่าน": GREEN, "ไม่ผ่าน": RED, "ไม่ใช่ 13 หลัก": YELLOW})


def build_compare(wb):
    ws = wb.create_sheet("4_เทียบรายคน")
    titles = ["ลำดับบนใบ", "เลขบัตร (OCR)", "ชื่อ-สกุล (OCR)", "จับคู่ด้วย", "แถวในระบบ",
              "seq ระบบ", "เลขบัตร (ระบบ)", "ชื่อ-สกุล (ระบบ)", "สถานะในระบบ", "",
              "เลขบัตรที่จับคู่ (ล้าง)", "คีย์ที่จับคู่", "เลขบัตรตรง", "ชื่อตรง", "สกุลตรง",
              "ลายเซ็นครบ", "ชม. ตรงที่อนุมัติ", "ผลเครื่อง", "ผลเจ้าหน้าที่", "ผลเครื่องถูกไหม",
              "เหตุผลที่ไม่เขียว"]
    write_header(ws, titles, [8, 16, 30, 11, 8, 7, 16, 30, 16, 2,
                              16, 26, 9, 9, 9, 9, 11, 10, 14, 20, 40])
    staff = DataValidation(type="list", formula1='"อนุมัติ,Pending"', allow_blank=True)
    ws.add_data_validation(staff)
    staff.add(f"S2:S{ROWS + 1}")
    thr_sig = f"{SUM}!$B$4"
    thr_ocr = f"{SUM}!$B$5"
    for r in range(2, ROWS + 2):
        o = r  # แถวเดียวกันในชีต OCR
        # แถวที่มีแค่ลายเซ็น (เช่น ชื่อเขียนมือที่ OCR อ่านไม่ได้) ก็ต้องนับด้วย
        has = f'{OCR}!C{o}&{OCR}!D{o}&{OCR}!E{o}&{OCR}!F{o}&{OCR}!G{o}<>""'
        ws[f"A{r}"] = f'=IF({has},{OCR}!A{o},"")'
        ws[f"B{r}"] = f'=IF({has},{OCR}!C{o},"")'
        ws[f"C{r}"] = f'=IF({has},TRIM({OCR}!D{o}&" "&{OCR}!E{o}),"")'
        by_id = f'IF({OCR}!Q{o}="",NA(),MATCH({OCR}!Q{o},{SYS}!$N:$N,0))'
        by_name = (f'IF({OCR}!T{o}="",NA(),IFERROR(MATCH({OCR}!T{o},{SYS}!$Q:$Q,0),'
                   f'MATCH({OCR}!AB{o},{SYS}!$Q:$Q,0)))')
        ws[f"D{r}"] = (f'=IF(NOT({has}),"",IF(ISNUMBER({by_id}),"เลขบัตร",'
                       f'IF(ISNUMBER({by_name}),"ชื่อ-สกุล","ไม่พบ")))')
        ws[f"E{r}"] = (f'=IF(D{r}="เลขบัตร",{by_id},IF(D{r}="ชื่อ-สกุล",{by_name},""))')
        ws[f"F{r}"] = f'=IF(E{r}="","",INDEX({SYS}!$A:$A,E{r}))'
        ws[f"G{r}"] = f'=IF(E{r}="","",INDEX({SYS}!$C:$C,E{r}))'
        ws[f"H{r}"] = (f'=IF(E{r}="","",TRIM(INDEX({SYS}!$D:$D,E{r})&" "&INDEX({SYS}!$E:$E,E{r})'
                       f'&" "&INDEX({SYS}!$F:$F,E{r})))')
        ws[f"I{r}"] = f'=IF(E{r}="","",INDEX({SYS}!$T:$T,E{r}))'
        ws[f"K{r}"] = f'=IF(E{r}="","",INDEX({SYS}!$N:$N,E{r}))'
        ws[f"L{r}"] = f'=IF(E{r}="","",INDEX({SYS}!$Q:$Q,E{r}))'
        ws[f"M{r}"] = (f'=IF(E{r}="","",IF({OCR}!Q{o}="","OCR ว่าง",'
                       f'IF({OCR}!Q{o}=K{r},"ตรง","ไม่ตรง")))')
        ws[f"N{r}"] = (f'=IF(E{r}="","",IF(OR({OCR}!R{o}=INDEX({SYS}!$O:$O,E{r}),'
                       f'{OCR}!AA{o}=INDEX({SYS}!$O:$O,E{r})),"ตรง","ไม่ตรง"))')
        ws[f"O{r}"] = f'=IF(E{r}="","",IF({OCR}!S{o}=INDEX({SYS}!$P:$P,E{r}),"ตรง","ไม่ตรง"))'
        ws[f"P{r}"] = f'=IF(NOT({has}),"",IF(AND({OCR}!F{o}="มี",{OCR}!G{o}="มี"),"ครบ","ไม่ครบ"))'
        ws[f"Q{r}"] = f'=IF(E{r}="","",INDEX({SYS}!$U:$U,E{r}))'
        sig_ok = f'OR({OCR}!H{o}="",N({OCR}!H{o})>={thr_sig})'
        ocr_ok = f'OR({OCR}!I{o}="",N({OCR}!I{o})>={thr_ocr})'
        # คนเดียวกันถูกจับคู่มากกว่า 1 แถวในใบ (เช่น เซ็นซ้ำ หรือ OCR อ่านเลขผิดไปชนคนอื่น)
        dup = f'IF(E{r}="",FALSE,COUNTIF($E$2:$E${ROWS + 1},E{r})>1)'
        no_count = f'ISNUMBER(SEARCH("ไม่นับ",{OCR}!O{o}))'
        # ลงชื่อไม่ครบ แต่หน่วยงานหักชั่วโมงในระบบแล้ว -> ให้คนตรวจว่าหักถูกไหม (ไม่ตีตก)
        deducted = (f'AND(P{r}="ไม่ครบ",IF(E{r}="",FALSE,'
                    f'INDEX({SYS}!$R:$R,N(E{r}))<N({CRS}!$P$2)))')
        # หาในระบบไม่เจอ เพราะ OCR อ่านไม่ออก (เช่น ลายมือ) -> ห้ามตีตกเอง ให้คนหา
        unreadable = (f'AND(D{r}="ไม่พบ",OR(AND({OCR}!Q{o}="",{OCR}!T{o}=""),'
                      f'NOT({ocr_ok})))')
        ws[f"R{r}"] = (f'=IF(NOT({has}),"",IF({deducted},"เหลือง",IF({no_count},"แดง",'
                       f'IF({unreadable},"เหลือง",'
                       f'IF(OR(D{r}="ไม่พบ",P{r}="ไม่ครบ"),"แดง",'
                       f'IF(AND(M{r}="ตรง",N{r}="ตรง",O{r}="ตรง",Q{r}="ตรง",{sig_ok},{ocr_ok},'
                       f'NOT({dup})),"เขียว","เหลือง"))))))')
        ws[f"T{r}"] = (f'=IF(OR(R{r}="",S{r}=""),"",IF(R{r}="เหลือง","ส่งคนตรวจ",'
                       f'IF(AND(R{r}="เขียว",S{r}="อนุมัติ"),"ถูก",'
                       f'IF(AND(R{r}="แดง",S{r}="Pending"),"ถูก",'
                       f'IF(R{r}="เขียว","ผ่านผิด (อันตราย)","ตีตกผิด")))))')
        ws[f"U{r}"] = (f'=IF(OR(R{r}="",R{r}="เขียว"),"",'
                       f'IF({unreadable},"OCR อ่านไม่ชัด ให้คนหาในระบบ; ",'
                       f'IF(D{r}="ไม่พบ","ไม่พบในระบบ; ",""))'
                       f'&IF({no_count},"ใบระบุไม่นับชั่วโมง; ","")'
                       f'&IF({deducted},"ลงชื่อไม่ครบ ระบบหักชั่วโมงแล้ว ตรวจว่าหักถูกไหม; ","")'
                       f'&IF(P{r}="ไม่ครบ","ลายเซ็นไม่ครบ; ","")'
                       f'&IF(M{r}="ไม่ตรง","เลขบัตรไม่ตรง; ","")'
                       f'&IF(M{r}="OCR ว่าง","OCR อ่านเลขบัตรไม่ได้; ","")'
                       f'&IF({dup},"ชื่อซ้ำในใบ; ","")'
                       f'&IF(N{r}="ไม่ตรง","ชื่อไม่ตรง; ","")'
                       f'&IF(O{r}="ไม่ตรง","สกุลไม่ตรง; ","")'
                       f'&IF(Q{r}="ไม่ตรง","ชม.ไม่ตรงที่อนุมัติ; ","")'
                       f'&IF(NOT({sig_ok}),"ลายเซ็นเช้า-บ่ายต่างกัน; ","")'
                       f'&IF(NOT({ocr_ok}),"OCR ไม่มั่นใจ; ",""))')
    paint(ws, list("ABCDEFGHIKLMNOPQRTU"), CALC_FILL)
    paint(ws, ["S"], TRUTH_FILL)
    add_result_colors(ws, f"R2:R{ROWS + 1}", {"เขียว": GREEN, "เหลือง": YELLOW, "แดง": RED})
    add_result_colors(ws, f"M2:Q{ROWS + 1}", {"ตรง": GREEN, "ครบ": GREEN, "ไม่ตรง": RED, "ไม่ครบ": RED,
                                              "OCR ว่าง": YELLOW})
    add_result_colors(ws, f"T2:T{ROWS + 1}", {"ถูก": GREEN, "ส่งคนตรวจ": YELLOW,
                                              "ผ่านผิด (อันตราย)": RED, "ตีตกผิด": RED})
    add_result_colors(ws, f"D2:D{ROWS + 1}", {"ไม่พบ": RED, "ชื่อ-สกุล": YELLOW})


def build_summary(wb):
    ws = wb.create_sheet("5_สรุป")
    ws.column_dimensions["A"].width = 46
    ws.column_dimensions["B"].width = 14
    ws.column_dimensions["C"].width = 14
    ws.column_dimensions["D"].width = 14
    ws.column_dimensions["E"].width = 50
    bold = Font(bold=True)

    def section(row, title):
        ws[f"A{row}"] = title
        ws[f"A{row}"].font = Font(bold=True, color="FFFFFF")
        for col in "ABCDE":
            ws[f"{col}{row}"].fill = HEAD_FILL

    section(1, "หลักสูตร")
    ws["A2"] = "รหัสหลักสูตร"
    ws["B2"] = f"={CRS}!C2"

    section(3, "เกณฑ์ (แก้ได้)")
    ws["A4"] = "คะแนนลายเซ็นเช้า-บ่ายขั้นต่ำ"
    ws["B4"] = 0.5
    ws["A5"] = "ความมั่นใจ OCR ขั้นต่ำ"
    ws["B5"] = 0.9
    ws["B4"].fill = ws["B5"].fill = INPUT_FILL
    ws["E4"] = "ต่ำกว่าเกณฑ์ = เหลือง (ให้คนตรวจ)"

    section(7, "A. ความแม่นยำ OCR (เทียบค่าที่คนกรอก)")
    ws["B7"], ws["C7"], ws["D7"] = "ถูก", "ผิด", "% ถูก"
    for col in "BCD":
        ws[f"{col}7"].font = Font(bold=True, color="FFFFFF")
    acc_rows = [("เลขบัตร", "V"), ("ชื่อ", "W"), ("สกุล", "X"), ("ลายเซ็นเช้า (มี/ไม่มี)", "Y"),
                ("ลายเซ็นบ่าย (มี/ไม่มี)", "Z")]
    for i, (label, col) in enumerate(acc_rows, 8):
        ws[f"A{i}"] = label
        ws[f"B{i}"] = f'=COUNTIF({OCR}!{col}:{col},"ถูก")'
        ws[f"C{i}"] = f'=COUNTIF({OCR}!{col}:{col},"ผิด")'
        ws[f"D{i}"] = f'=IF(B{i}+C{i}=0,"",B{i}/(B{i}+C{i}))'
        ws[f"D{i}"].number_format = "0.0%"
    ws["A13"] = "เลขบัตรที่ OCR ได้ แต่หลักสุดท้ายไม่ผ่าน"
    ws["B13"] = f'=COUNTIF({OCR}!U:U,"ไม่ผ่าน")'
    ws["E13"] = "เลขพวกนี้อ่านผิดแน่นอน ควรเป็นเหลืองเสมอ"

    section(15, "B. จับคู่ OCR กับระบบ")
    ws["A16"] = "แถวในผล OCR"
    ws["B16"] = f'=COUNTIF({CMP}!D:D,"?*")-1'
    ws["A17"] = "จับคู่ได้ด้วยเลขบัตร"
    ws["B17"] = f'=COUNTIF({CMP}!D:D,"เลขบัตร")'
    ws["A18"] = "จับคู่ได้ด้วยชื่อ-สกุลเท่านั้น"
    ws["B18"] = f'=COUNTIF({CMP}!D:D,"ชื่อ-สกุล")'
    ws["A19"] = "ไม่พบในระบบ"
    ws["B19"] = f'=COUNTIF({CMP}!D:D,"ไม่พบ")'
    ws["A20"] = "รายชื่อในระบบทั้งหมด"
    ws["B20"] = f'=COUNTIF({SYS}!V:V,"?*")-1'
    ws["A21"] = "มีในระบบ แต่ไม่พบในใบ"
    ws["B21"] = f'=COUNTIF({SYS}!V:V,"ไม่พบในใบ")'
    ws["A22"] = "ชั่วโมงในระบบไม่ตรงที่อนุมัติ"
    ws["B22"] = f'=COUNTIF({SYS}!U:U,"ไม่ตรง")'
    for i in range(17, 20):
        ws[f"C{i}"] = f'=IF($B$16<=0,"",B{i}/$B$16)'
        ws[f"C{i}"].number_format = "0.0%"

    section(24, "C. ผลเครื่อง (ลดงานได้เท่าไร)")
    for i, (label, value) in enumerate([("เขียว (เครื่องให้ผ่าน)", "เขียว"),
                                        ("เหลือง (ให้คนตรวจ)", "เหลือง"),
                                        ("แดง (ไม่ผ่าน)", "แดง")], 25):
        ws[f"A{i}"] = label
        ws[f"B{i}"] = f'=COUNTIF({CMP}!R:R,"{value}")'
        ws[f"C{i}"] = f'=IF($B$16<=0,"",B{i}/$B$16)'
        ws[f"C{i}"].number_format = "0.0%"

    section(29, "D. ผลเครื่องเทียบผลเจ้าหน้าที่")
    for i, (label, value) in enumerate([("ถูก", "ถูก"), ("ส่งคนตรวจ", "ส่งคนตรวจ"),
                                        ("ผ่านผิด (อันตราย ต้องเป็น 0)", "ผ่านผิด (อันตราย)"),
                                        ("ตีตกผิด", "ตีตกผิด")], 30):
        ws[f"A{i}"] = label
        ws[f"B{i}"] = f'=COUNTIF({CMP}!T:T,"{value}")'
    ws["A34"] = "แถวที่เจ้าหน้าที่ตัดสินแล้ว"
    ws["B34"] = "=SUM(B30:B33)"
    ws["A35"] = "% ผลเครื่องถูก (ไม่นับแถวเหลือง)"
    ws["B35"] = '=IF(B30+B32+B33=0,"",B30/(B30+B32+B33))'
    ws["B35"].number_format = "0.0%"
    ws["E32"] = "ถ้าไม่เป็น 0 ให้ขึ้นเกณฑ์ B4 / B5 แล้วดูใหม่"
    for r in (2, 16, 25, 32, 35):
        ws[f"A{r}"].font = bold
    ws.conditional_formatting.add("B32", CellIsRule(operator="greaterThan", formula=["0"], fill=RED))
    ws.conditional_formatting.add("B32", CellIsRule(operator="equal", formula=["0"], fill=GREEN))


def add_result_colors(ws, cell_range, mapping):
    for text, fill in mapping.items():
        ws.conditional_formatting.add(
            cell_range, CellIsRule(operator="equal", formula=[f'"{text}"'], fill=fill))


def main(out_path):
    wb = Workbook()
    build_howto(wb)
    build_course_system(wb)
    build_course_compare(wb)
    build_system_list(wb)
    build_ocr(wb)
    build_compare(wb)
    build_summary(wb)
    wb.save(out_path)
    print("saved", out_path)


if __name__ == "__main__":
    main(sys.argv[1])
