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
import json
import os
import re
import statistics
import sys
import urllib.request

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
               "หมึกเช้า", "หมึกบ่าย", "เลขบัตร (ดิบ)", "ลายเซ็นรายวัน", "เลข CPA (OCR)"]
# ลายเซ็นรายวัน = ใบหลายวัน: "23 พ.ย. 69 09.00-12.15=มี@2;23 พ.ย. 69 13.15-16.30=มี@2;..." (ป้าย=ผล@หน้า)
# "_img" = รูปแถว (JPEG base64) ส่งให้เบราว์เซอร์แสดงในตาราง ไม่เขียนลง CSV และหน้าเว็บไม่ส่งต่อให้ PHP

HEADER_WORDS = ("เช้า", "บ่าย", "ลำดับ", "ชื่อ", "บัตร", "CPA", "ลายมือ", "ลายเซ็น", "ลงชื่อ", "สกุล")
SIGN_WORDS = ("ลายมือ", "ลงชื่อ", "ลายเซ็น", "เช้า", "บ่าย")
# คำหัวตารางที่ลงมาอยู่ใต้เส้นหัวตาราง (ชื่อ / สกุล แยกสองบรรทัด) ห้ามนับเป็นแถวคน
HEADER_CELLS = ("สกุล", "นามสกุล", "ชื่อ", "ชื่อสกุล", "ชื่อ-สกุล", "ลำดับ")
NOT_NAME_WORDS = (
    "สำนัก", "บริษัท", "จำกัด", "บจก", "มหาชน", "CPD", "หจก", "โรงแรม", "โรงแร่ม", "ถนน",
    "ค่าธรรมเนียม", "หน้าที่", "ด้วยตนเอง", "ผู้อื่น", "ไม่สามารถ", "สภาวิชาชีพ", "ตามแบบ",
    "รหัสไปรษ", "นิติบุคคล", "วันที่ยื่น", "ขอรับรอง", "เพลินจิต", "รหัสหน่วยงาน", "เลขที่ผู้รับ",
)
FOOTER_STOP_WORDS = (
    "ด้วยตนเอง", "ไม่สามารถให้ผู้อื่น", "สภาวิชาชีพ", "ตามแบบที่สภา", "รหัสไปรษ",
    "นิติบุคคลเลขที่", "วันที่ยื่น", "ข้าพเจ้าขอรับรอง", "ผู้มีอำนาจลงนาม",
)
PREFIXES = ("ผศ.ดร.", "รศ.ดร.", "ศ.ดร.", "ว่าที่ร.ต.", "ว่าที่ ร.ต.", "ผศ.", "รศ.", "ดร.", "นางสาว", "น.ส.", "นส.", "น.ส", "น.ล.", "นล.", "นาย", "นาง", "คุณ")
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

# คำหัวตารางทุกแบบที่เคยเจอ -> คำหลักที่โค้ดใช้ตัดสิน (ไฟล์แต่ละหน่วยงานเขียนหัวตารางไม่เหมือนกัน)
# รวมคำที่ OCR อ่านผิดบ่อย (ช/ซ, ไม้เอกหาย) และหัวภาษาอังกฤษ เจอไฟล์แบบใหม่ ให้เพิ่มคำในรายการนี้
# คำภาษาอังกฤษเขียนตัวเล็ก (เทียบแบบไม่สนตัวพิมพ์)
HEAD_ALIASES = {
    "เช้า": ("เช้า", "เซ้า", "ช่วงเข้า", "morning", "a.m.", "ก่อนเที่ยง"),
    "บ่าย": ("บ่าย", "บาย", "afternoon", "p.m.", "หลังเที่ยง"),
    "ลำดับ": ("ลำดับ", "ลําดับ", "no.", "seq"),
    "ชื่อ": ("ชื่อ", "ซื่อ", "ชือ", "ซือ", "first name", "full name", "name-surname"),
    "สกุล": ("สกุล", "สกล", "surname", "last name", "family name"),
    "บัตร": ("บัตร", "ประชาชน", "เลขประจำตัว", "id card", "citizen", "national id", "identification"),
    "CPA": ("cpa", "ผู้สอบ", "ใบอนุญาต"),
    "ลงชื่อ": ("ลงชื่อ", "ลงซื่อ", "ลายมือ", "ลายเซ็น", "ลายเข็น", "ลายเฆ็น", "ลายเซน", "เซ็นชื่อ", "signature", "sign here"),
}


NOT_NAME_HEADS = ("แผนก", "ฝ่าย", "organization", "หน่วยงาน", "บริษัท", "องค์กร", "company", "department")


def canon_head(text):
    """ข้อความหัวตาราง + คำหลักของทุกคำที่ตรงกับ HEAD_ALIASES
    เช่น "ลงซื่อรอบเซ้า" -> "ลงซื่อรอบเซ้า ชื่อ เช้า ลงชื่อ" ใช้กับหัวตารางเท่านั้น ไม่ใช้กับชื่อคน"""
    low = text.lower().replace("\u0e4d\u0e32", "\u0e33")  # ํ + า (OCR แยกสระอำ) -> ำ
    extra = []
    for main, words in HEAD_ALIASES.items():
        if main not in text and any(w in low for w in words):
            extra.append(main)
    if not extra:
        return text
    return text + " " + " ".join(extra)


def center(box):
    if len(box) == 4 and not hasattr(box[0], "__len__"):
        return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return sum(p[0] for p in box) / len(box), sum(p[1] for p in box) / len(box)


THAI_DIGITS = str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789")


def thai_to_arabic(text):
    """เลขไทย -> เลขอารบิก (ใบบางหน่วยงานพิมพ์เลขบัตรและวันที่เป็นเลขไทย)"""
    return text.translate(THAI_DIGITS)


def box_size(box):
    """(กว้าง, สูง) ของกรอบข้อความ"""
    if len(box) == 4 and not hasattr(box[0], "__len__"):
        return box[2] - box[0], box[3] - box[1]
    xs, ys = [p[0] for p in box], [p[1] for p in box]
    return max(xs) - min(xs), max(ys) - min(ys)


def digits(text):
    return re.sub(r"\D", "", thai_to_arabic(text))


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


# ชื่อภาษาอังกฤษ 2-4 คำ ตัวอักษรล้วน (ไม่มีเลข จุลภาค หรือ Co., Ltd) เช่น "Ginn Charoenchitrwattana"
# ใบนี้เป็นใบภาษาอังกฤษหรือไม่ (ตั้งใน read_page จากหัวตาราง Morning/Afternoon ใช้ต่อกับหน้าที่ไม่มีหัวตาราง)
SHEET = {"latin_names": False}
LATIN_NAME = re.compile(r"^[A-Za-z][A-Za-z.\x27-]+(?: [A-Za-z][A-Za-z.\x27-]+){1,3}$")


def looks_like_name(text):
    t = drop_lead_number(text)
    if not t or any(w in t for w in NOT_NAME_WORDS):
        return False
    if SHEET["latin_names"] and not re.search(r"\d", t) and LATIN_NAME.match(t):
        return True  # ใบภาษาอังกฤษ เช่น "Apiracha Watcharapongkitti" (เปิดเฉพาะใบที่มีหัวตารางอังกฤษ ไม่งั้นคอลัมน์ "Finance and accounting" ในใบไทยจะถูกนับเป็นชื่อ)
    # ห้ามมีเลขติดกันตั้งแต่ 2 หลัก (วันที่/เวลา/รหัสเก้าอี้) หรือตัวเลขเกิน 1 ตัว แต่ยอมให้มีเลขหลุด 1 ตัวในชื่อไทยยาว
    # เพราะ OCR ภาพสแกนมักอ่านสระ/อักษรไทย 1 ตัวเพี้ยนเป็นเลข (เช่น า -> 1, อ -> 0)
    if re.search(r"\d{2}", t) or len(re.findall(r"\d", t)) > 1:
        return False
    thai = len(re.findall(r"[\u0E00-\u0E7F]", t))
    non_space = len(t.replace(" ", ""))
    if re.search(r"\d", t):
        return thai >= 4 and thai >= 0.7 * non_space
    return thai >= 3 and thai >= 0.6 * non_space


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

    def __init__(self, bounds, am, pm, id_col, name_cols, header_bottom, slots=None, nohours=-1, cpa_col=-1):
        self.cpa_col = cpa_col  # คอลัมน์เลขทะเบียนผู้สอบบัญชี (CPA) -1 = ไม่มี
        self.nohours = nohours  # คอลัมน์ "กรณีไม่เก็บชั่วโมง โปรดลงนาม" (-1 = ไม่มี)
        self.bounds, self.am, self.pm = bounds, am, pm
        self.id_col, self.name_cols, self.header_bottom = id_col, name_cols, header_bottom
        # ใบหลายวัน: [(คอลัมน์, ป้าย "23 พ.ย. 69 09.00-12.15")] เรียงซ้ายไปขวา (ใบเช้า/บ่ายธรรมดา = ว่าง)
        self.slots = slots or []

    def sign_cols(self):
        """คอลัมน์ลายเซ็นทั้งหมด (ไม่นับเป็นชื่อ/เลขบัตร)"""
        return {self.am, self.pm, self.nohours} | {c for c, _ in self.slots}

    def col_of(self, x):
        for i in range(len(self.bounds) - 1):
            if self.bounds[i] <= x < self.bounds[i + 1]:
                return i
        return -1


DAY_HEAD = re.compile(r"^วันที่\s*(\d{1,2})\s*([^\s\d]+)\s*(\d{2,4})?")
TIME_RANGE = re.compile(r"(\d{1,2})\s*[.:]\s*(\d{2})\s*[-\u2013]+\s*(\d{1,2})\s*[.:]\s*(\d{2})")


THAI_MONTHS = (("ม.ค", "มกรา"), ("ก.พ", "กุมภา"), ("มี.ค", "มีนา"), ("เม.ย", "เมษา"), ("พ.ค", "พฤษภา"),
               ("มิ.ย", "มิถุนา"), ("ก.ค", "กรกฎา"), ("ส.ค", "สิงหา"), ("ก.ย", "กันยา"), ("ต.ค", "ตุลา"),
               ("พ.ย", "พฤศจิ"), ("ธ.ค", "ธันวา"))
PAGE_DATE = re.compile(r"(?<![\d\-–])(\d{1,2})\s*([\u0E01-\u0E2E\u0E30-\u0E4C.]{3,12})\s*(?:พ\.?\s*ศ\.?)?\s*(\d{4}|\d{2})(?!\d)")
DATE_RANGE = re.compile(r"\d{1,2}\s*[-–]\s*\d{1,2}\s*[\u0E01-\u0E4C]|ระหว่าง|ถึง")


def page_date(lines, bottom):
    """ใบเช้า/บ่ายที่แยกหน้าตามวัน: วันที่บนหัวกระดาษของหน้านั้น เช่น "วันพุธที่ 16 ธันวาคม 2569" -> "16 ธ.ค. 69"
    ข้ามบรรทัดที่เป็นช่วงวันที่ ("16-17 ธันวาคม", "ระหว่างวันที่") ไม่พบ = "" (หน้าต่อใช้วันของหน้าก่อน)"""
    for ln in sorted(lines, key=lambda x: x["cy"]):
        if bottom and ln["cy"] >= bottom:
            break
        text = ln["text"]
        if DATE_RANGE.search(text):
            continue
        for m in PAGE_DATE.finditer(text):
            word = m.group(2).replace(" ", "")
            for short, full in THAI_MONTHS:
                if word.startswith(short) or word.startswith(full):
                    day = int(m.group(1))
                    year = m.group(3)[-2:]
                    if 1 <= day <= 31:
                        return "%d %s. %s" % (day, short, year)
    return ""


def is_day_head(ln):
    """หัวคอลัมน์แบบ "วันที่ 23 พ.ย. 69" (ขึ้นต้นด้วยคำว่า วันที่ ไม่ใช่ "ระหว่างวันที่ ...")"""
    return len(ln["text"]) <= MAX_HEADER_LEN + 15 and DAY_HEAD.match(ln["text"]) is not None


def slot_label(text):
    """ข้อความหัวคอลัมน์ -> "23 พ.ย. 69 09.00-12.15" (ไม่มีเวลาก็ได้) หรือ "" ถ้าไม่ใช่หัวรายวัน"""
    m = DAY_HEAD.match(text.strip())
    if not m:
        return ""
    label = " ".join(part for part in (m.group(1), m.group(2), m.group(3)) if part)
    t = TIME_RANGE.search(text)
    if t:
        label += " %s.%s-%s.%s" % (t.group(1).zfill(2), t.group(2), t.group(3).zfill(2), t.group(4))
    return label


# ใบแบบ "ใบลงทะเบียน รอบที่ N (เวลา ...)": 1 หน้า = 1 รอบ มีช่อง "เซ็นชื่อลงทะเบียน" ช่องเดียว
# และช่อง "กรณีไม่เก็บชั่วโมง โปรดลงนาม" (คนที่ลงนามช่องนี้ = ไม่ขอนับชั่วโมง)
REG_HEAD = re.compile(r"(เซ็น|ลงชื่อ|ลายเซ็น|ลายมือชื่อ)(ชื่อ)?ลงทะเบียน")
ROUND_TITLE = re.compile(r"รอบที่\s*(\d+)")


def is_reg_head(ln):
    return REG_HEAD.search(ln["text"].replace(" ", "")) is not None


def round_label(lines):
    """ชื่อรอบจากหัวกระดาษ "ใบลงทะเบียน รอบที่ 1 (...)" -> "รอบที่ 1" (ไม่พบ = "ลงทะเบียน")"""
    for ln in sorted(lines, key=lambda x: x["cy"]):
        m = ROUND_TITLE.search(ln["text"])
        if m and "ลงทะเบียน" in ln["text"]:
            return "รอบที่ " + m.group(1)
    return "ลงทะเบียน"


def name_slots(slots):
    """ป้ายช่องลายเซ็นให้เหมือนกันทุกหน้า
    วันเดียวกัน 2 ช่อง = "23 พ.ย. 69 เช้า" / "บ่าย" (เวลาที่ OCR อ่านต่างกันได้ จึงไม่ใช้เป็นป้าย)
    วันเดียวกันมากกว่า 2 ช่อง = "ช่วงที่ N", คนละวัน = วันที่อย่างเดียว"""
    dates = [re.sub(r"\s+\d{1,2}\.\d{2}-\d{1,2}\.\d{2}$", "", label) for _, label in slots]
    out = []
    for i, ((col, _), date) in enumerate(zip(slots, dates)):
        same = [k for k, d in enumerate(dates) if d == date]
        if len(same) == 1:
            out.append((col, date))
        elif len(same) == 2:
            out.append((col, date + (" เช้า" if i == same[0] else " บ่าย")))
        else:
            out.append((col, "%s ช่วงที่ %d" % (date, same.index(i) + 1)))
    return out


ONE_TIME = re.compile(r"(?<!\d)([01]?\d|2[0-3])\s*[.:]\s*([0-5]\d)\s*(?:น|พ|am|pm)?\.?(?!\d)", re.IGNORECASE)

def is_am_word(text):
    return "เช้า" in canon_head(text)


def is_pm_word(text):
    return "บ่าย" in canon_head(text)


def start_minute(text):
    """เวลาเริ่มเป็นนาทีตั้งแต่ 00:00 เช่น "13.30 น." -> 810, "09.00-12.15" -> 540 (ไม่มีเวลา = -1)"""
    t = TIME_RANGE.search(text)
    if t:
        return int(t.group(1)) * 60 + int(t.group(2))
    t = ONE_TIME.search(text)
    if t:
        return int(t.group(1)) * 60 + int(t.group(2))
    return -1


def time_heads(lines, page_h):
    """หัวคอลัมน์ลายเซ็นที่เขียนเป็นช่วงเวลา ("09.00-12.15 น." / "13.15-17.30 น.")
    หรือเวลาเริ่ม/จบสำหรับหลักสูตรครึ่งวัน ("13.30 น." / "16.45 น.")
    ต้องมีอย่างน้อย 2 ช่องในแถวเดียวกัน (เวลาบรรทัดเดียวบนหัวกระดาษไม่นับ)"""
    cand = sorted((ln for ln in lines
                   if ln["cy"] < page_h * 0.5 and len(ln["text"]) <= MAX_HEADER_LEN
                   and not ln["text"].strip().startswith("วันที่")
                   and (TIME_RANGE.search(ln["text"])
                        or (len(ln["text"].strip()) <= 18 and ONE_TIME.search(ln["text"])))),
                  key=lambda ln: ln["cy"])
    for first in cand:
        row = [ln for ln in cand if abs(ln["cy"] - first["cy"]) <= 40]
        if len(row) >= 2:
            return row
    return []


DOC_TITLE_PREFIXES = ("ใบลง", "ใบเซ็น", "แบบลง", "ใบรายชื่อ")


def is_single_sign_head(ln):
    """หัวคอลัมน์ลายเซ็นเดี่ยว (เช่น ใบครึ่งวัน/in-house ที่มีแค่คอลัมน์ 'ลายเซ็น' หรือ 'ลายมือชื่อ' ช่องเดียว)"""
    raw = ln["text"].strip()
    if raw.startswith(DOC_TITLE_PREFIXES):
        return False
    text = canon_head(raw)
    return len(raw) <= MAX_HEADER_LEN and "ลงชื่อ" in text and "บัตร" not in text and "ชื่อ-สกุล" not in text


def find_header(lines, page_h):
    kw = [ln for ln in lines
          if len(ln["text"]) <= MAX_HEADER_LEN and ln["cy"] < page_h * 0.5
          and any(w in canon_head(ln["text"]) for w in HEADER_WORDS)]
    days = [ln for ln in lines if ln["cy"] < page_h * 0.5 and is_day_head(ln)]
    regs = [ln for ln in lines if ln["cy"] < page_h * 0.5 and is_reg_head(ln)]
    times = time_heads(lines, page_h)
    singles = [ln for ln in kw if is_single_sign_head(ln)]
    # หัวคอลัมน์อื่นในตาราง (ไม่นับช่องลงชื่อเอง เพราะ "ลงชื่อ" มีคำว่า "ชื่อ" อยู่ข้างใน)
    col_kw = [ln for ln in kw
              if not is_single_sign_head(ln)
              and not ln["text"].strip().startswith(DOC_TITLE_PREFIXES)
              and any(w in canon_head(ln["text"]) for w in ("ลำดับ", "บัตร", "ชื่อ", "สกุล", "CPA"))]
    if singles and col_kw:
        # เลือกเฉพาะหัวคอลัมน์ลายเซ็นที่อยู่แนวเดียวกับแถวหัวตาราง (กันชื่อเรื่องบนหัวกระดาษหลุดเข้ามา)
        scored = [(sum(1 for k in col_kw if abs(s["cy"] - k["cy"]) <= 60), s) for s in singles]
        best_hits = max(hits for hits, _ in scored)
        singles = [s for hits, s in scored if hits == best_hits and hits > 0]
    else:
        singles = []
    # ใบรายชื่อที่มีหัวตาราง (ลำดับ / ชื่อ / สกุล / บัตร / CPA) พร้อมคอลัมน์ 'ลายเซ็น' ช่องเดียว
    has_table_kw = bool(col_kw)
    if (not any(is_am_word(ln["text"]) or is_pm_word(ln["text"]) for ln in kw)
            and len(days) < 2 and not regs and not times
            and not (singles and has_table_kw)):
        return None, None
    # หัวตารางคือกลุ่มบรรทัดรอบๆ คำว่า เช้า/บ่าย (เอาเฉพาะแถวหัวตารางด้านบนสุด ไม่ให้ลากลงไปโดนชื่อคนในตาราง เช่น นามสกุล "ส้มเช้า")
    sign_y = [ln["cy"] for ln in kw
              if (is_am_word(ln["text"]) or is_pm_word(ln["text"]))
              and not any(ln["text"].strip().startswith(p) for p in PREFIXES)]
    if sign_y:
        first_y = min(sign_y)
        sign_y = [y for y in sign_y if y - first_y <= 90]
    if not sign_y and regs:
        sign_y = [ln["cy"] for ln in regs]
    if not sign_y and times and len(days) < 2:
        sign_y = [ln["cy"] for ln in times]
    from_singles = False
    if not sign_y and singles and len(days) < 2:
        sign_y = [ln["cy"] for ln in singles]
        from_singles = True
    if not sign_y:
        # ใบหลายวัน: หัวคอลัมน์ 2 บรรทัด (วันที่ / เวลา) ใช้ถึงบรรทัดเวลา
        first_day = min(ln["cy"] for ln in days)
        sign_y = [ln["cy"] for ln in days] + [ln["cy"] for ln in lines
                                              if TIME_RANGE.search(ln["text"]) and first_day <= ln["cy"] <= first_day + 150]
    top_pad = 45 if from_singles else 90
    top, bottom = min(sign_y) - top_pad, max(sign_y) + 45
    # หัวตาราง 2 ชั้น: ชั้นบน "ลงชื่อช่วงเช้า/บ่าย" ชั้นล่าง "ลำดับ / ชื่อ / นามสกุล / รหัส ..." อยู่ต่ำกว่าเส้นตัดเดิม
    # ถ้าเจอบรรทัด "ลำดับ" ใต้เส้นตัดในระยะใกล้ ขยายหัวตารางให้รวมแถวชื่อคอลัมน์ทั้งแถว
    lead_y = [ln["cy"] for ln in lines
              if bottom < ln["cy"] <= bottom + 80 and len(ln["text"]) <= MAX_HEADER_LEN
              and canon_head(ln["text"]).strip() == "ลำดับ"]
    if lead_y:
        row_y = min(lead_y)
        extra = [ln["cy"] for ln in lines
                 if bottom < ln["cy"] <= row_y + 15 and len(ln["text"]) <= MAX_HEADER_LEN]
        bottom = max(extra) + 20
    header = [ln for ln in lines if top <= ln["cy"] <= bottom and len(ln["text"]) <= MAX_HEADER_LEN]
    return header, bottom


def build_layout(lines, header, header_bottom, xs, prev_bounds=None, title_round="ลงทะเบียน"):
    if len(xs) >= 5:
        bounds = list(xs)
    elif prev_bounds is not None and len(prev_bounds) >= 6:
        # หน้านี้หาเส้นตารางไม่เจอ (เช่น ตารางสั้น เส้นจาง) ใช้ขอบคอลัมน์ของหน้าก่อน (ใบชุดเดียวกัน ขนาดเท่ากัน)
        bounds = list(prev_bounds)
    else:
        # ไม่มีเส้นตาราง: แบ่งคอลัมน์ที่กึ่งกลางระหว่างข้อความหัวตาราง
        anchors = sorted({round(ln["cx"] / 40) * 40 for ln in header})
        mids = [(a + b) / 2 for a, b in zip(anchors, anchors[1:])]
        bounds = [0] + mids + [10 ** 6]
    layout = Layout(bounds, -1, -1, -1, [], header_bottom)

    head_text = {}
    for ln in header:
        c = layout.col_of(ln["cx"])
        head_text[c] = head_text.get(c, "") + " " + canon_head(ln["text"])
    # ใบหลายวัน: คอลัมน์ที่หัวเป็น "วันที่ ..." ทุกคอลัมน์คือช่องลายเซ็น (วันละ 1 ช่อง หรือ เช้า/บ่ายต่อวัน)
    day_cols = {}
    for ln in header:
        if is_day_head(ln):
            day_cols.setdefault(layout.col_of(ln["cx"]), []).append(ln)
    if len(day_cols) >= 2:
        for c in sorted(day_cols):
            if c < 0:
                continue
            # รวมบรรทัดวันที่ + บรรทัดเวลาของคอลัมน์เดียวกัน
            col_text = " ".join(ln["text"] for ln in sorted((x for x in header if layout.col_of(x["cx"]) == c),
                                                            key=lambda x: x["cy"]))
            label = slot_label(col_text)
            if label:
                layout.slots.append((c, label))
        layout.slots = name_slots(layout.slots)
    reg_cols = [c for c, t in head_text.items() if c >= 0 and REG_HEAD.search(t.replace(" ", ""))]
    if len(layout.slots) < 2 and reg_cols:
        # ใบแบบรอบลงทะเบียน: ช่องเซ็นช่องเดียวต่อหน้า ป้ายช่อง = รอบที่ N
        layout.slots = [(reg_cols[0], title_round)]
        layout.am = layout.pm = reg_cols[0]
        for c, t in head_text.items():
            if c >= 0 and "ไม่เก็บ" in t.replace(" ", ""):
                layout.nohours = c
    elif len(layout.slots) >= 2:
        layout.am, layout.pm = layout.slots[0][0], layout.slots[1][0]
    else:
        # ใบหลายวันแบบมีหลายคอลัมน์ เช้า/บ่าย (เช่น 15 ธ.ค. เช้า/บ่าย + 16 ธ.ค. เช้า/บ่าย = 4 ช่อง)
        am_pm_cols = sorted(c for c, t in head_text.items() if c >= 0 and (is_am_word(t) or is_pm_word(t)))
        if len(am_pm_cols) >= 3:
            last_date = ""
            day_i = 0
            for c in am_pm_cols:
                col_raw = " ".join(
                    ln["text"] for ln in sorted((x for x in header if layout.col_of(x["cx"]) == c),
                                                key=lambda x: x["cy"])
                )
                dm = re.search(r"(\d{1,2})\s*([^\s\d]+)\s*(\d{2,4})", col_raw)
                if dm:
                    last_date = f"{dm.group(1)} {dm.group(2)} {dm.group(3)}"
                elif is_am_word(head_text[c]):
                    day_i += 1
                    last_date = f"วันที่ {day_i}"
                period = "เช้า" if is_am_word(head_text[c]) else "บ่าย"
                label = f"{last_date} {period}".strip() if last_date else f"ช่วงที่ {len(layout.slots) + 1}"
                layout.slots.append((c, label))
            layout.am, layout.pm = layout.slots[0][0], layout.slots[1][0]
        else:
            layout.slots = []
            for c, t in head_text.items():
                if is_am_word(t) and layout.am < 0:
                    layout.am = c
                if is_pm_word(t) and layout.pm < 0:
                    layout.pm = c
            # หาคำเช้า/บ่ายไม่ครบ (OCR อ่านผิด หรือหลักสูตรครึ่งวันใช้เวลาเริ่ม/จบ เช่น 13.30 น. / 16.45 น.)
            time_cols = sorted(((c, start_minute(t)) for c, t in head_text.items() if c >= 0 and start_minute(t) >= 0),
                               key=lambda item: (item[1], item[0]))
            for c, mins in time_cols:
                if mins < 12 * 60 and layout.am < 0 and c != layout.pm:
                    layout.am = c
                if mins >= 12 * 60 and layout.pm < 0 and c != layout.am:
                    layout.pm = c
            # ครึ่งวัน (ทั้ง 2 ช่องอยู่หลังเที่ยงหรือก่อนเที่ยงทั้งคู่ เช่น 13.30 น. กับ 16.45 น.): ช่องเวลาแรก = เช้า(เริ่ม), ช่องหลัง = บ่าย(จบ)
            if len(time_cols) >= 2 and (layout.am < 0 or layout.pm < 0):
                layout.am, layout.pm = time_cols[0][0], time_cols[-1][0]
            # ใบครึ่งวัน/in-house ที่มีช่อง "ลายเซ็น" / "ลายมือชื่อ" ช่องเดียว (ไม่มีเช้า/บ่าย)
            if layout.am < 0 and layout.pm < 0:
                sign_cols = sorted(
                    c for c, t in head_text.items()
                    if c >= 0 and "ลงชื่อ" in t and "บัตร" not in t and "ชื่อ-สกุล" not in t
                )
                if len(sign_cols) == 1:
                    layout.slots = [(sign_cols[0], title_round)]
                    layout.am = layout.pm = sign_cols[0]
            # ใบที่มีช่องเซ็นช่องเดียวชื่อ "ช่วงเช้า" (หรือ "ช่วงบ่าย") ไม่มีอีกช่อง = ช่องเซ็นเดี่ยว
            if (layout.am < 0) != (layout.pm < 0) and not layout.slots and len(xs) >= 5:
                only_col = layout.am if layout.am >= 0 else layout.pm
                layout.slots = [(only_col, title_round)]
                layout.am = layout.pm = only_col
    if layout.am < 0 or layout.pm < 0 or (layout.am == layout.pm and not layout.slots):
        return None

    body = [ln for ln in lines if ln["cy"] > header_bottom]
    n_cols = len(bounds) - 1
    id_score = [0.0] * n_cols
    name_score = [0] * n_cols
    for ln in body:
        c = layout.col_of(ln["cx"])
        if c < 0 or c in layout.sign_cols():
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
    elif max(id_score) == 0.5:
        # ใบลายมือที่ OCR ทั้งหน้ายังอ่านเลข 13 หลักไม่ครบ แต่หัวคอลัมน์ระบุชัดว่าเป็นเลขบัตรประชาชน
        id_heads = [c for c, t in head_text.items()
                    if 0 <= c < n_cols and c not in layout.sign_cols() and c != layout.cpa_col
                    and re.search(r"เลขบัตร|บัตรประชาชน|เลขประจำตัว", t.replace(" ", ""))
                    and not re.search(r"ผู้สอบ|CPA|ผู้ทำบัญชี", t.replace(" ", ""))]
        if len(id_heads) == 1:
            layout.id_col = id_heads[0]

    # คอลัมน์เลขทะเบียนผู้สอบบัญชี: หัวมีคำว่า ใบอนุญาต / ผู้สอบบัญชี / CPA / ทะเบียน (ไม่ใช่คอลัมน์เลขบัตรหรือผู้ทำบัญชี)
    for c, t in head_text.items():
        h = t.replace(" ", "")
        if (0 <= c < n_cols and c not in layout.sign_cols() and c != layout.id_col
                and re.search(r"ใบอนุญาต|ผู้สอบ|CPA|ทะเบียน", h) and not re.search(r"บัตร|ประชาชน|ผู้ทำบัญชี", h)):
            layout.cpa_col = c
    # หัว "ชื่อแผนก / ฝ่าย", "Organization name", "ชื่อบริษัท" ไม่ใช่ชื่อคน
    labelled = [c for c, t in head_text.items()
                if ("ชื่อ" in t or "สกุล" in t) and not any(w in t for w in SIGN_WORDS)
                and not any(w in t.lower() for w in NOT_NAME_HEADS)
                and 0 <= c < n_cols and c not in layout.sign_cols() and c != layout.cpa_col]
    if not labelled and max(name_score) > 0:
        labelled = [name_score.index(max(name_score))]
    if labelled:
        # รวมคอลัมน์ข้างๆ ที่ไม่มีหัว แต่เนื้อหาเป็นชื่อ (หัว "ชื่อ นามสกุล" ที่ merge หลายช่อง)
        cols = set(labelled)
        rows_seen = max(1, max(name_score))
        for c in sorted(labelled):
            for step in (-1, 1):
                k = c + step
                while 0 <= k < n_cols and k not in head_text and k not in layout.sign_cols() \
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
    """แถวที่รวม 2 คนขึ้นไป (เส้นตารางหาย/จาง หรือสูงผิดปกติ) แบ่งกึ่งกลางระหว่างแต่ละกลุ่มชื่อ/เลขบัตร"""
    if not rows:
        return []
    median = statistics.median(b - a for a, b in rows)
    out = []
    for a, b in rows:
        # ใช้กลุ่มชื่อก่อน; ถ้ามีไม่ถึง 2 กลุ่ม ลองเช็กกลุ่มเลขบัตร 13 หลักในกรอบเดียวกัน
        centers = name_groups(lines, layout, a, b)
        if len(centers) < 2 and layout.id_col >= 0:
            id_ys = sorted(
                ln["cy"] for ln in lines
                if a <= ln["cy"] < b and layout.col_of(ln["cx"]) == layout.id_col and ids_in(ln["text"])
            )
            groups = []
            for y in id_ys:
                if groups and y - groups[-1][-1] < 25:
                    groups[-1].append(y)
                else:
                    groups.append([y])
            if len(groups) >= 2:
                centers = [statistics.mean(g) for g in groups]

        # แบ่งทันทีเมื่อพบ >= 2 กลุ่มชัดเจน (และห่างกัน >= 25px) โดยไม่รอแค่ > 1.7*median
        # เพราะบางหน้ามีแถวสูงผิดปกติหลายแถวทำให้ค่า median เพี้ยน หรือแถว 2 คนรวมกันสูงแค่ 1.4-1.6 เท่า
        if len(centers) >= 2 and (b - a > median * 1.15 or (centers[-1] - centers[0]) >= 25):
            cuts = [a] + [(c1 + c2) / 2 for c1, c2 in zip(centers, centers[1:])] + [b]
            out += [(cuts[i], cuts[i + 1]) for i in range(len(cuts) - 1)]
        else:
            out.append((a, b))
    return out


# ---------------- ให้ AI (vision) ช่วยดูลายเซ็นที่ OCR ไม่แน่ใจ และอ่านหัวกระดาษ ----------------
# ปิดไว้ตามค่าตั้งต้น เปิดด้วยตัวแปรสภาพแวดล้อม OCR_LLM_URL
#   - ผ่าน Bifrost (แนะนำ):
#       OCR_LLM_URL=https://bifrost.tfac.or.th/v1/chat/completions
#       OCR_LLM_KEY=<x-bf-vk>               (หรือใช้ BIFROST_VK; ห้ามเขียน key ลงโค้ด)
#       OCR_LLM_CACHE_KEY=internal          (หรือใช้ CACHE_KEY)
#       OCR_LLM_MODEL=qwen4:35b-a3b-q4_K_M
#       OCR_LLM_HEADER=1                    (ไม่บังคับ: ให้ AI ช่วยอ่านหัวกระดาษหน้าแรก ไม่มีเลขบัตรในรูป)
#   - หรือต่อ Ollama ตรง (รุ่นเดิม):
#       OCR_LLM_URL=http://127.0.0.1:11435
# ใช้โมเดลที่รันภายในองค์กรเท่านั้น ส่งเฉพาะรูปช่องลายเซ็นหรือหัวกระดาษ (ไม่มีเลขบัตรในรูป)
LLM_URL = os.environ.get("OCR_LLM_URL", "").rstrip("/")
LLM_MODEL = os.environ.get("OCR_LLM_MODEL", "qwen4:35b-a3b-q4_K_M")
LLM_KEY = os.environ.get("OCR_LLM_KEY") or os.environ.get("BIFROST_VK", "")
LLM_CACHE_KEY = os.environ.get("OCR_LLM_CACHE_KEY") or os.environ.get("CACHE_KEY", "internal")
LLM_HEADER_ENABLED = os.environ.get("OCR_LLM_HEADER", "0").strip().lower() in ("1", "true", "yes")
LLM_TIMEOUT = int(os.environ.get("OCR_LLM_TIMEOUT", "120"))
LLM_PROMPT = ("รูปนี้คือช่องลงลายมือชื่อ 1 ช่องในใบลงทะเบียนภาษาไทย. "
              "ถ้ามีลายมือเขียนชื่อหรือลายเซ็น (ตัวอักษรหรือเส้นหมึกเขียนด้วยมือ ยาวกว่าขีดสั้น ๆ) ให้ signed=true. "
              "ถ้าช่องว่าง หรือมีแค่ขีดสั้น ๆ ขีดกลาง (-) หรือเส้นตาราง ให้ signed=false. "
              'ตอบ JSON เท่านั้น: {"signed": true|false, "reason": "สั้น ๆ"}')
LLM_HEADER_PROMPT = (
    "อ่านข้อมูลหัวกระดาษใบลงทะเบียนอบรมนี้ (เฉพาะข้อความที่มองเห็นจริง ห้ามเดา ถ้าไม่มีให้ใส่ค่าว่าง \"\"). "
    "ตอบเป็น JSON เท่านั้นตามรูปแบบนี้:\n"
    '{"course_code": "", "course_name": "", "date_text": "", "location": "", "speaker": ""}'
)
_llm_failed = False


def _is_bifrost_mode():
    return "/chat/completions" in LLM_URL or bool(LLM_KEY)


def _parse_json_reply(text):
    """แกะ JSON จากคำตอบของโมเดล (รองรับกรณีมี ```json ... ``` ครอบมา)"""
    s = (text or "").strip()
    if s.startswith("```"):
        s = re.sub(r"^```(?:json)?\s*", "", s, flags=re.IGNORECASE)
        s = re.sub(r"\s*```$", "", s)
    try:
        return json.loads(s)
    except ValueError:
        m = re.search(r"\{.*\}", s, flags=re.DOTALL)
        if m:
            return json.loads(m.group(0))
        raise


def _llm_chat_json(prompt, img, max_tokens=256):
    """ส่งรูป + prompt ไป Bifrost (OpenAI-compatible) หรือ Ollama ตรง แล้วคืนค่า dict JSON หรือ None"""
    global _llm_failed
    if not LLM_URL or _llm_failed or img is None or img.size == 0:
        return None
    ok, buf = cv2.imencode(".png", img)
    if not ok:
        return None
    b64 = base64.b64encode(buf.tobytes()).decode("ascii")

    if _is_bifrost_mode():
        url = LLM_URL if "/chat/completions" in LLM_URL else (LLM_URL + "/v1/chat/completions")
        body = {
            "model": LLM_MODEL,
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": "data:image/png;base64," + b64}},
                ],
            }],
            "reasoning_effort": "none",
            "temperature": 0,
            "max_tokens": max_tokens,
            "stream": False,
        }
        headers = {"Content-Type": "application/json"}
        if LLM_KEY:
            headers["x-bf-vk"] = LLM_KEY
        if LLM_CACHE_KEY:
            headers["x-bf-cache-key"] = LLM_CACHE_KEY
    else:
        url = LLM_URL + "/api/chat"
        body = {
            "model": LLM_MODEL,
            "stream": False,
            "think": False,
            "format": "json",
            "options": {"temperature": 0},
            "messages": [{"role": "user", "content": prompt, "images": [b64]}],
        }
        headers = {"Content-Type": "application/json"}

    request = urllib.request.Request(url, json.dumps(body).encode("utf-8"), headers)
    try:
        with urllib.request.urlopen(request, timeout=LLM_TIMEOUT) as response:
            raw = json.loads(response.read().decode("utf-8"))
        if _is_bifrost_mode():
            content = raw["choices"][0]["message"]["content"]
        else:
            content = raw["message"]["content"]
        if isinstance(content, list):
            content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
        parsed = _parse_json_reply(content)
        return parsed if isinstance(parsed, dict) else None
    except (OSError, ValueError, KeyError, IndexError) as exc:
        _llm_failed = True  # ต่อไม่ติดครั้งเดียว ข้ามไปทั้งไฟล์ ไม่ให้ OCR ช้าลง
        print(f"AI (LLM) ใช้งานไม่ได้ ({type(exc).__name__}: {exc}) ที่ {url} ใช้ผล OCR อย่างเดียว")
        return None


def llm_signed(cell_img):
    """AI ดูรูปช่องลายเซ็น: True = มี, False = ไม่มี, None = ถามไม่ได้ (ปิดไว้ / ต่อไม่ติด / ตอบผิดรูปแบบ)"""
    answer = _llm_chat_json(LLM_PROMPT, cell_img, max_tokens=128)
    if not answer:
        return None
    return answer["signed"] if isinstance(answer.get("signed"), bool) else None


def llm_read_header(gray, header_bottom, header_out):
    """ให้ AI (vision) ช่วยอ่านหัวกระดาษเหนือตาราง 1 ครั้งต่อไฟล์ (ไม่มีเลขบัตรหรือรายชื่อผู้เข้าอบรม)
    เปิดใช้เมื่อตั้ง OCR_LLM_URL และ OCR_LLM_HEADER=1 เท่านั้น"""
    if not LLM_HEADER_ENABLED or not LLM_URL or header_out is None or header_bottom <= 40:
        return
    crop = gray[0:int(min(gray.shape[0], header_bottom)), :]
    if crop.size == 0:
        return
    # ย่อความกว้างไม่เกิน 1400px เพื่อลด token และเวลาตอบสนอง
    if crop.shape[1] > PAGE_IMG_WIDTH:
        scale = PAGE_IMG_WIDTH / float(crop.shape[1])
        crop = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    answer = _llm_chat_json(LLM_HEADER_PROMPT, crop, max_tokens=512)
    if not answer:
        return
    for key in ("course_code", "course_name", "date_text", "location", "speaker"):
        val = thai_to_arabic(str(answer.get(key) or "").strip())
        val = mask_ids(val)
        if val and val not in header_out:
            header_out.append(val)


def ai_refine(label, cell_img):
    """ผลลายเซ็นของ OCR + ความเห็น AI
    OCR "มี" = ไม่ถาม | "ไม่แน่ใจ": AI ตอบมี = มี, ตอบไม่มี = ไม่มี
    OCR "ไม่มี": AI ตอบไม่มี = ไม่มี, ตอบมี = ไม่แน่ใจ (ขัดกัน ให้เจ้าหน้าที่ดู ไม่ให้ AI ตัดสินเอง)"""
    if label == "มี":
        return label
    answer = llm_signed(cell_img)
    if answer is None:
        return label
    if label == "ไม่แน่ใจ":
        return "มี" if answer else "ไม่มี"
    return "ไม่แน่ใจ" if answer else "ไม่มี"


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
            rows = split_tall_rows(rows, lines, layout)
            return rows_above(rows, lines, layout) + rows + rows_below(rows, lines, layout)
    key_cols = set(layout.name_cols) | {layout.id_col}
    ys_c = sorted(ln["cy"] for ln in lines
                  if ln["cy"] > layout.header_bottom and layout.col_of(ln["cx"]) in key_cols)
    if len(ys_c) < 2:
        # หน้าที่เส้นตารางเอียง/จางจนหาไม่เจอ และรายชื่อเป็นลายมือล้วน: ใช้เลขลำดับในคอลัมน์ซ้ายสุด ("1", "2", ...) หาแถวแทน
        seq_ys = sorted(ln["cy"] for ln in lines
                        if ln["cy"] > layout.header_bottom and layout.col_of(ln["cx"]) == 0
                        and re.fullmatch(r"\d{1,3}", ln["text"].strip()))
        if len(seq_ys) >= 2:
            ys_c = seq_ys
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
    return _clamped_group_rows(groups, gap, min_y=layout.header_bottom)


def _clamped_group_rows(groups, gap, min_y=None, max_y=None):
    """สร้างกรอบแถวจากกลุ่มบรรทัด โดยจำกัดขอบระหว่างแถวติดกันไว้ที่กึ่งกลาง ไม่ให้กรอบแถวหนึ่งกินล้ำอีกแถว"""
    centers = [statistics.mean(g) for g in groups]
    out = []
    for i, c in enumerate(centers):
        top = (centers[i - 1] + c) / 2 if i > 0 else c - gap / 2
        bot = (c + centers[i + 1]) / 2 if i + 1 < len(centers) else c + gap / 2
        if min_y is not None:
            top = max(top, min_y)
        if max_y is not None:
            bot = min(bot, max_y)
        if bot > top:
            out.append((top, bot))
    return out


def rows_above(rows, lines, layout):
    """เส้นตารางด้านบนจางจนหาไม่เจอ (เช่น ใบสแกนที่เส้นของแถวแรกๆ หาย): แถวที่อยู่เหนือเส้นแรก
    หาจากบรรทัดชื่อ/เลขบัตรแทน (ไม่งั้นแถวบนสุดทั้งหมดจะหายไปจากผล)"""
    first = rows[0][0]
    key_cols = set(layout.name_cols) | {layout.id_col}
    ys_c = sorted(ln["cy"] for ln in lines
                  if layout.header_bottom < ln["cy"] < first - 10 and layout.col_of(ln["cx"]) in key_cols)
    if not ys_c:
        return []
    groups = [[ys_c[0]]]
    for y in ys_c[1:]:
        if y - groups[-1][-1] < 25:
            groups[-1].append(y)
        else:
            groups.append([y])
    gap = statistics.median(b - a for a, b in rows)
    return _clamped_group_rows(groups, gap, min_y=layout.header_bottom, max_y=first)


def rows_below(rows, lines, layout):
    """เส้นตารางล่างบางหน้าจางจนหาไม่เจอ: แถวที่อยู่ใต้เส้นสุดท้ายหาจากบรรทัดชื่อ/เลขบัตรแทน
    หยุดก่อนข้อความหมายเหตุ/ท้ายกระดาษ (เช่น 'ไม่สามารถให้ผู้อื่น...', 'รหัสไปรษณีย์') ไม่ให้หลุดมาเป็นแถวเกิน"""
    last = rows[-1][1]
    footer_ys = [ln["cy"] for ln in lines if ln["cy"] > last and any(w in ln["text"] for w in FOOTER_STOP_WORDS)]
    stop_y = min(footer_ys) - 5 if footer_ys else None
    key_cols = set(layout.name_cols) | {layout.id_col}
    ys_c = sorted(ln["cy"] for ln in lines
                  if ln["cy"] > last + 10
                  and (stop_y is None or ln["cy"] < stop_y)
                  and layout.col_of(ln["cx"]) in key_cols
                  and not any(w in ln["text"] for w in NOT_NAME_WORDS))
    if not ys_c:
        return []
    groups = [[ys_c[0]]]
    for y in ys_c[1:]:
        if y - groups[-1][-1] < 25:
            groups[-1].append(y)
        else:
            groups.append([y])
    gap = statistics.median(b - a for a, b in rows)
    return _clamped_group_rows(groups, gap, min_y=last, max_y=stop_y)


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


HEADER_REREAD_WORDS = ("วัน", "หลักสูตร", "บริษัท", "สมาคม", "สถาบัน", "โรงแรม", "อาคาร", "สถานที่",
                       "วิทยากร", "ผู้บรรยาย", "รหัส", "256", "202", "พ.ศ")


def _ocr_read_relaxed(ocr, crop, drop_below=0.45, junk_below=0.5):
    """อ่านเฉพาะช่องที่รอบปกติไม่ได้ข้อความ (OpenThai2.2 ค่าตั้งต้นทิ้งบรรทัดที่ conf < 0.8 หรือสระเพี้ยนที่ < 0.9)
    ผ่อนเกณฑ์ชั่วคราวเฉพาะช่องนี้ แล้วคืนค่าเดิมทันทีใน finally"""
    rc = getattr(ocr, "cfg", {}).get("rec")
    if not isinstance(rc, dict):
        return ocr.read(crop)
    old_drop, old_junk = rc.get("drop_below"), rc.get("junk_below")
    try:
        if old_drop is not None:
            rc["drop_below"] = min(old_drop, drop_below)
        if old_junk is not None:
            rc["junk_below"] = min(old_junk, junk_below)
        return ocr.read(crop)
    finally:
        if old_drop is not None:
            rc["drop_below"] = old_drop
        if old_junk is not None:
            rc["junk_below"] = old_junk


def keep_header_reread(ocr, gray, lines, header_bottom, header_out):
    """อ่านหัวกระดาษ (ชื่อหลักสูตร วันที่ วิทยากร สถานที่) ซ้ำทั้งก้อน (1x และขยาย 2x)
    ใบสแกนตัวเล็กอ่านรอบแรกผิด เช่น "ฯ1 ธันวาคม 2569" หรือ "1ฯ ธันวาดม 2561"
    การตัดเฉพาะหัวกระดาษแล้วขยายช่วยให้อ่านได้ "11 ธันวาคม 2569" แม่นขึ้น (ฝั่ง PHP เลือกบรรทัดที่ตรง)"""
    if header_out is None:
        return
    # รวมทั้งบรรทัดยาวและบรรทัดสั้นที่มีคำสำคัญของหัวกระดาษ (เช่น บรรทัดวันที่อย่างเดียวที่สั้นกว่า 40 ตัวอักษร)
    cand_lines = [ln for ln in lines
                  if ln["cy"] < header_bottom
                  and (len(ln["text"]) > MAX_HEADER_LEN
                       or any(w in ln["text"] for w in HEADER_REREAD_WORDS))]
    if not cand_lines:
        return
    y0 = int(max(0, min(ln["cy"] for ln in cand_lines) - 35))
    y1 = int(min(gray.shape[0], header_bottom, max(ln["cy"] for ln in cand_lines) + 35))
    crop = gray[y0:y1, :]
    if crop.size == 0:
        return
    crops = [crop]
    # ขยาย 2 เท่า (คุมความกว้างไม่เกิน 3200px เพื่อความเร็ว) ช่วยตัวเลขเล็กในหัวเอกสาร
    scale = min(float(CROP_SCALE), 3200.0 / max(1, crop.shape[1]))
    if scale > 1.15:
        crops.append(cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC))
    for img in crops:
        for ln in ocr.read(img)["lines"]:
            text = mask_ids(thai_to_arabic(ln["text"].strip()))
            if text and text not in header_out:
                header_out.append(text)


def keep_footer(header_out, lines, top):
    """เก็บบรรทัดใต้ตาราง (ต่ำกว่า top) เช่น ชื่อบริษัทที่พิมพ์ไว้ท้ายใบลงชื่อ
    ส่งรวมไปกับหัวกระดาษ ใช้เทียบชื่อหน่วยงาน"""
    if header_out is None:
        return
    for ln in sorted(lines, key=lambda ln: (ln["cy"], ln["cx"])):
        text = mask_ids(ln["text"])
        if ln["cy"] > top and text not in header_out:
            header_out.append(text)


def read_name_again(ocr, gray, layout, y0, y1, splitter, allow_relaxed=False):
    """อ่านช่องชื่อซ้ำ โดยตัดเฉพาะช่อง (เผื่อขอบ) แล้วขยาย CROP_SCALE เท่า
    อ่านทั้งหน้า ตัวอักษรเล็ก บางครั้งตกตัวซ้ำ เช่น "ปัณณ์มณี" อ่านเป็น "ปัณ์มณี"
    ใช้เป็นคำอ่านที่ 2 (และถ้า allow_relaxed=True และรอบปกติอ่านไม่ได้เลย จะผ่อน confidence ลงชั่วคราว)"""
    texts = []
    for col in layout.name_cols:
        x0 = int(max(0, layout.bounds[col] - CROP_PAD))
        x1 = int(min(gray.shape[1], layout.bounds[col + 1] + CROP_PAD))
        crop = gray[int(max(0, y0)):int(y1), x0:x1]
        if crop.size == 0:
            continue
        crop = cv2.resize(crop, None, fx=CROP_SCALE, fy=CROP_SCALE, interpolation=cv2.INTER_CUBIC)
        res_lines = ocr.read(crop)["lines"]
        if not res_lines and allow_relaxed:
            res_lines = _ocr_read_relaxed(ocr, crop)["lines"]
        lines = [(center(ln["box"])[0], ln["text"].strip()) for ln in res_lines if ln["text"].strip()]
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
        text = thai_to_arabic(" ".join(ln["text"] for ln in ocr.read(big)["lines"]))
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


# หัวตารางภาษาอังกฤษ -> คำไทยที่โค้ดส่วนอื่นรู้จัก (แปลงเฉพาะบรรทัดที่เป็นคำนี้คำเดียว)
ENGLISH_HEADS = {"morning": "เช้า", "afternoon": "บ่าย", "name": "ชื่อ-สกุล", "no.": "ลำดับ", "no": "ลำดับ"}


def lines_of(result):
    """ผล OCR ของ ocr.read -> list ของบรรทัด (เลขไทยแปลงเป็นอารบิกแล้ว)"""
    lines = []
    for ln in result["lines"]:
        text = thai_to_arabic(ln["text"].strip())
        is_head = text.lower() in ("morning", "afternoon")
        text = ENGLISH_HEADS.get(text.lower(), text)
        if text:
            cx, cy = center(ln["box"])
            lines.append({"text": text, "conf": float(ln["confidence"]), "cx": cx, "cy": cy,
                          "w": box_size(ln["box"])[0], "en_head": is_head})
    return lines


TOP_WORDS = ("ลงทะเบียน", "ลายมือชื่อ", "หลักสูตร", "ระหว่างวันที่", "ลำดับ", "เลขประจำตัว")


def keyword_side(lines, page_h):
    """หัวกระดาษ / หัวตาราง อยู่ครึ่งบน (+1) หรือครึ่งล่าง (-1) ของหน้า, 0 = ไม่พบคำ"""
    ys = [ln["cy"] for ln in lines if any(w in ln["text"] for w in TOP_WORDS)]
    if not ys:
        return 0
    return 1 if statistics.mean(ys) < page_h / 2 else -1


def orient_page(ocr, gray, prev_turn=0):
    """หมุนหน้าให้ตั้งตรง (ใบหลายวันมักสแกนแนวนอนแล้วหมุนมา)
    เครื่องอ่านอ่านตัวอักษรที่เอียง/กลับหัวได้อยู่แล้ว แต่ตำแหน่งบรรทัดยังอยู่ในแนวผิด
    จึงดูแค่ทิศของบรรทัด: บรรทัดส่วนใหญ่ตั้ง = หมุน 90 องศาตามเข็ม
    แล้วดูว่าหัวกระดาษอยู่ครึ่งบนหรือไม่ ถ้าอยู่ครึ่งล่างให้กลับอีก 180 องศา
    คืน (gray ที่หมุนแล้ว, ผล OCR, ทิศที่ใช้ 0-3 ตาม np.rot90)"""
    result = ocr.read(gray)
    sizes = [box_size(ln["box"]) for ln in result["lines"] if ln["text"].strip()]
    tall = sum(1 for w, h in sizes if h > w * 1.5)
    vertical = len(sizes) >= 5 and tall > len(sizes) * 0.5
    turn = 3 if vertical else 0
    if turn:
        gray = np.ascontiguousarray(np.rot90(gray, turn))
        result = ocr.read(gray)
    side = keyword_side(lines_of(result), gray.shape[0])
    if side < 0:
        turn = (turn + 2) % 4
        gray = np.ascontiguousarray(np.rot90(gray, 2))
        result = ocr.read(gray)
    elif side == 0 and vertical and prev_turn:
        # หน้าต่อที่ไม่มีหัวกระดาษ: ใช้ทิศเดียวกับหน้าก่อน
        if prev_turn != turn:
            gray = np.ascontiguousarray(np.rot90(gray, 2))
            result = ocr.read(gray)
            turn = prev_turn
    return gray, result, turn

def sum_signatures(sigs):
    """หลายช่อง -> ผลเดียว: มีทุกช่อง = มี, มีช่องที่ไม่มี = ไม่มี, นอกนั้น = ไม่แน่ใจ"""
    if all(s == "มี" for s in sigs):
        return "มี"
    if any(s == "ไม่มี" for s in sigs):
        return "ไม่มี"
    return "ไม่แน่ใจ"


def person_key(row):
    """รวมแถวคนเดียวกันข้ามหน้า: เลขบัตรที่หลักสุดท้ายผ่าน = คีย์หลัก ไม่งั้นใช้ชื่อ-สกุล"""
    id_no = row["เลขบัตร (OCR)"]
    if checksum_ok_safe(id_no):
        return "id:" + id_no
    if row.get("เลข CPA (OCR)"):
        return "cpa:" + row["เลข CPA (OCR)"]
    return name_key_of(row)


def name_key_of(row):
    """คีย์จากชื่อ-สกุลอย่างเดียว ("" ถ้าอ่านชื่อไม่ได้)"""
    name = norm(strip_prefix(row["ชื่อ (OCR)"])) + norm(row["สกุล (OCR)"])
    return "name:" + name if name else ""


def slot_labels_of(row):
    """ป้ายช่องลายเซ็นรายวันของแถว เช่น {"16 ธ.ค. 69 เช้า", "16 ธ.ค. 69 บ่าย"}"""
    return set(p.rsplit("=", 1)[0] for p in row["ลายเซ็นรายวัน"].split(";") if p)


def split_days_by_page(rows):
    """ใบเช้า/บ่ายธรรมดาที่แยกหน้าตามวัน (หัวกระดาษแต่ละหน้าเป็นคนละวัน เช่น หน้า 1-3 = 16 ธ.ค., หน้า 4-6 = 17 ธ.ค.)
    ให้ลายเซ็นเช้า/บ่ายของแต่ละแถวเป็นช่องรายวัน "16 ธ.ค. 69 เช้า" / "16 ธ.ค. 69 บ่าย" แล้ว merge_days รวมคนเดียวกันทุกวัน
    ใช้เมื่อพบวันที่บนหัวกระดาษอย่างน้อย 2 วัน และไม่มีแถวใดมีช่องรายวันอยู่แล้ว (ใบวันเดียวไม่เปลี่ยน)"""
    if any(row.get("ลายเซ็นรายวัน") for row in rows):
        return
    last = ""
    page_dates = {}
    for row in sorted(rows, key=lambda r: int(r["หน้า"])):
        pno = int(row["หน้า"])
        if pno not in page_dates:
            page_dates[pno] = row.get("_pdate") or last  # หน้าต่อที่ไม่มีวันที่ = วันเดียวกับหน้าก่อน
            last = page_dates[pno]
    if len(set(d for d in page_dates.values() if d)) < 2:
        return
    for row in rows:
        date = page_dates.get(int(row["หน้า"]), "")
        if not date:
            continue
        pno = int(row["หน้า"])
        row["ลายเซ็นรายวัน"] = "%s เช้า=%s@%d;%s บ่าย=%s@%d" % (
            date, row["ลายเซ็นเช้า (OCR)"], pno, date, row["ลายเซ็นบ่าย (OCR)"], pno)


def merge_days(rows):
    """ใบหลายวัน: คนเดียวกันอยู่หลายหน้า (วันละกลุ่มหน้า) รวมเป็น 1 แถวต่อคน
    ช่องลายเซ็นรายวันรวมทุกวัน, ลายเซ็นเช้า/บ่ายของแถว = ผลรวมทุกช่อง
    ใบเช้า/บ่ายธรรมดา (ไม่มีช่องรายวัน) ไม่ผ่านฟังก์ชันนี้"""
    groups, order, name_index = {}, [], {}
    for row in rows:  # รอบแรก: แถวที่เลขบัตรผ่าน
        key = person_key(row)
        if key.startswith("id:"):
            name_key = name_key_of(row)
            # ชื่อเดียวกัน เลขบัตรต่างกันไม่เกิน 2 หลัก = อ่านเลขผิด (หลักสุดท้ายผ่านโดยบังเอิญ) ถือเป็นคนเดียวกัน
            same = name_index.get(name_key)
            if same and same != key and key not in groups and sum(a != b for a, b in zip(same[3:], key[3:])) <= 2:
                key = same
            if key not in groups:
                groups[key] = []
                order.append(key)
                name_index[name_key] = key
            groups[key].append(row)
    cpa_index = {}
    for row in rows:  # เลข CPA -> กลุ่มที่มีเลขบัตรผ่านแล้ว
        key = person_key({**row, "เลข CPA (OCR)": ""})
        if key.startswith("id:") and row.get("เลข CPA (OCR)"):
            cpa_index.setdefault("cpa:" + row["เลข CPA (OCR)"], key)
    for row in rows:  # รอบสอง: แถวที่อ่านเลขบัตรไม่ผ่าน ต่อเข้าคนที่เลข CPA หรือชื่อเดียวกัน
        key = person_key(row)
        if key.startswith("id:"):
            continue
        if not key:
            key = "row:%d" % id(row)  # ไม่มีทั้งเลขบัตรและชื่อ รวมกับใครไม่ได้
        if key in cpa_index:
            key = cpa_index[key]
        else:
            by_name_key = name_key_of(row)
            key = name_index.get(by_name_key, key)
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(row)
    merged = []
    for key in order:
        group = groups[key]
        main = dict(group[0])
        slots = {}
        # แถวยกเลิก/ไม่นับที่มีแถวลงชื่อใหม่ในวันเดียวกัน = เขียนผิดแล้วลงใหม่: ไม่เอาช่องของแถวนั้น และไม่ติด "ไม่นับ"
        # ถ้าวันนั้นไม่มีแถวอื่น (เช่น ระบุไม่นับชั่วโมงเฉพาะวันที่ 2) ยังใช้แถวนั้นและติดหมายเหตุเหมือนเดิม
        counted = [row for row in group if "ไม่นับ" not in row["หมายเหตุ"]]
        counted_labels = set()
        for row in counted:
            counted_labels |= slot_labels_of(row)
        redone = [row for row in group if row not in counted and counted and slot_labels_of(row) <= counted_labels]
        used = [row for row in group if row not in redone]
        for row in used:
            for part in row["ลายเซ็นรายวัน"].split(";"):
                if not part:
                    continue
                label, rest = part.rsplit("=", 1)
                sig, page = rest.rsplit("@", 1)
                old = slots.get(label)
                # ซ้ำช่องเดียวกัน: เอาผลที่ดีกว่า (มี > ไม่แน่ใจ > ไม่มี)
                rank = {"มี": 2, "ไม่แน่ใจ": 1, "ไม่มี": 0}
                if old is None or rank[sig] > rank[old[0]]:
                    slots[label] = (sig, page)
            if not main.get("เลข CPA (OCR)") and row.get("เลข CPA (OCR)"):
                main["เลข CPA (OCR)"] = row["เลข CPA (OCR)"]
            if not checksum_ok_safe(main["เลขบัตร (OCR)"]) and checksum_ok_safe(row["เลขบัตร (OCR)"]):
                main["เลขบัตร (OCR)"] = row["เลขบัตร (OCR)"]
                main["เลขบัตร (ดิบ)"] = ""
        ordered = sorted(slots.items(), key=lambda kv: int(kv[1][1]))  # เรียงตามหน้าที่พบ (หน้าเรียงตามวัน)
        main["หมายเหตุ"] = (counted or group)[0]["หมายเหตุ"]
        for row in used:
            if "ไม่นับ" in row["หมายเหตุ"]:
                main["หมายเหตุ"] = row["หมายเหตุ"]
        # ตำแหน่งแถวของคนนี้ทุกหน้า [หน้า, y0, y1] ให้หน้าต่างตรวจวาดกรอบสีฟ้าและ ✓ ได้ทุกหน้า (ไม่ส่งไป PHP)
        main["_pos"] = [[int(row["หน้า"]), row["_y0"], row["_y1"]] for row in group
                        if isinstance(row.get("_y0"), (int, float)) and isinstance(row.get("_y1"), (int, float))]
        main["ลายเซ็นรายวัน"] = ";".join("%s=%s@%s" % (label, sig, page) for label, (sig, page) in ordered)
        main["ลายเซ็นเช้า (OCR)"] = main["ลายเซ็นบ่าย (OCR)"] = sum_signatures([s for s, _ in slots.values()])
        main["คะแนนลายเซ็นเช้า-บ่ายเหมือนกัน (0-1)"] = ""
        if len(group) > 1:
            main["ความมั่นใจ OCR (0-1)"] = min([r["ความมั่นใจ OCR (0-1)"] for r in group
                                               if r["ความมั่นใจ OCR (0-1)"] != ""] or [""])
        merged.append(main)
    return merged


def read_page(ocr, gray, pno, layout_prev, splitter, header_out=None, result=None):
    page_h, page_w = gray.shape[0], gray.shape[1]
    lines = lines_of(result if result is not None else ocr.read(gray))
    if any(ln.get("en_head") for ln in lines):
        SHEET["latin_names"] = True  # หัวตาราง Morning / Afternoon = ใบภาษาอังกฤษ (หน้าต่อไปที่ไม่มีหัวตารางใช้ค่านี้ต่อ)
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
        layout = build_layout(lines, header, header_bottom, xs,
                              layout_prev.bounds if layout_prev is not None and layout_prev.slots else None,
                              round_label(lines))
    elif layout_prev is not None and not any(w in ln["text"] for ln in lines for w in ("เรียน", "ขอรับรอง")):
        # หน้าต่อไม่มีหัวตาราง แต่อาจมีหัวกระดาษ (ชื่อหลักสูตร สถานที่) ให้ข้ามส่วนนั้น
        title_y = [ln["cy"] for ln in lines if ln["cy"] < page_h * 0.3
                   and any(w in ln["text"] for w in ("หลักสูตร", "อบรม", "วิทยากร", "สถานที่"))]
        layout = Layout(layout_prev.bounds, layout_prev.am, layout_prev.pm, layout_prev.id_col,
                        layout_prev.name_cols, max(title_y) + 25 if title_y else 0, layout_prev.slots,
                        layout_prev.nohours, layout_prev.cpa_col)
        if len(xs) >= 5 and len(xs) == len(layout_prev.bounds):
            layout.bounds = list(xs)
    else:
        layout = None
    if layout is None:
        print(f"page {pno}: ไม่ใช่ใบลงชื่อ (ไม่มีช่องเช้า/บ่าย) ข้าม")
        keep_header(header_out, lines, page_h)  # หนังสือรับรอง มักมีชื่อหลักสูตร / วันที่
        return [], layout_prev
    keep_header(header_out, lines, layout.header_bottom)
    if layout_prev is None:
        keep_header_reread(ocr, gray, lines, layout.header_bottom, header_out)  # หน้าแรกที่มีหัวตาราง
        llm_read_header(gray, layout.header_bottom, header_out)  # ถ้าเปิด OCR_LLM_HEADER=1 ให้ AI ช่วยอ่านหัวกระดาษ
    if ys:
        keep_footer(header_out, lines, max(ys) + 5)  # ใต้เส้นล่างสุดของตาราง
    # ใบเช้า/บ่ายธรรมดา: วันที่บนหัวกระดาษของหน้านี้ (ใช้แยกวัน เมื่อหลักสูตรหลายวันแยกหน้าตามวัน)
    this_page_date = "" if layout.slots else page_date(lines, layout.header_bottom)

    out = []
    for y0, y1 in row_bounds(lines, layout, ys):
        try:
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
            first2, last2 = read_name_again(ocr, gray, layout, y0, y1, splitter, allow_relaxed=(not first))
            # รอบแรกอ่านชื่อไม่ได้เลย แต่การตัดช่องขยาย 2 เท่าอ่านได้ -> ยกมาเป็นชื่อหลักไม่ให้แถวถูกทิ้ง
            if not first and first2:
                first, last = first2, last2

            id_lines = by_col.get(layout.id_col, [])
            found = [i for ln in id_lines for i in ids_in(ln["text"])]
            if not found:  # บางใบใส่เลขบัตรไว้ช่อง "ผู้ทำบัญชี" แทน
                found = [i for ln in in_row if layout.col_of(ln["cx"]) not in layout.sign_cols()
                         for i in ids_in(ln["text"])]
            good = [i for i in found if checksum_ok(i)]
            id_no = (good or found or [""])[0]
            raw_id = ""
            if not checksum_ok_safe(id_no) and layout.id_col >= 0:
                again, raw_id = read_id_again(ocr, gray, layout, y0, y1)
                id_no = again or id_no
            if not id_no and id_lines:
                id_no = digits(" ".join(ln["text"] for ln in id_lines))  # เลขไม่ครบ 13 หลัก ให้ template จับ

            cpa_no = ""
            if layout.cpa_col >= 0:
                cpa_digits = digits(" ".join(ln["text"] for ln in by_col.get(layout.cpa_col, [])))
                cpa_no = cpa_digits if 3 <= len(cpa_digits) <= 7 else ""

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
            sig_am, sig_pm = ai_refine(sig_am, cell(layout.am)), ai_refine(sig_pm, cell(layout.pm))
            slot_sigs = []
            handwriting_slot = False
            if layout.slots:
                # ใบหลายวัน: อ่านทุกช่อง ผลรวมเช้า/บ่าย = ครบทุกช่องหรือไม่ (ใช้ตรรกะเดิมฝั่ง PHP)
                slot_sigs = [(label, ai_refine(sig_label(sc.ink(cell(c)))[0], cell(c))) for c, label in layout.slots]
                sig_am = sig_pm = sum_signatures([s for _, s in slot_sigs])
                score = None
                in_table_slot = (not ys) or (y1 <= max(ys) + 8)
                is_footer_slot = any(w in row_text for w in FOOTER_STOP_WORDS)
                has_sig_ink = any(s == "มี" for _, s in slot_sigs)
                # แถวเขียนมือ (OCR อ่านชื่อ/สกุล/เลขบัตรได้ไม่ครบ แต่มีลายเซ็นจริงในตาราง) ต้องเก็บไว้ให้เจ้าหน้าที่จับคู่เอง
                handwriting_slot = (not is_footer_slot and in_table_slot and has_sig_ink and (not first or not last))
                if not handwriting_slot and len(digits(id_no)) != 13 and (not first or not last or not has_sig_ink):
                    continue  # แถวหัวข้อกลุ่ม (เช่น "สำนักตรวจสอบ...") หรือแถวว่าง ไม่ใช่คน

            if layout.nohours >= 0:
                no_hours = ai_refine(sig_label(sc.ink(cell(layout.nohours)))[0], cell(layout.nohours))
                if no_hours == "มี" and not note:
                    note = "ใบระบุ ไม่นับชั่วโมง (ลงนามช่องไม่เก็บชั่วโมง)"

            if not (first or id_no or cpa_no) and sig_am == "ไม่มี" and sig_pm == "ไม่มี":
                continue  # แถวว่าง
            if layout.id_col < 0 and not first and not handwriting_slot:
                continue  # ใบไม่มีเลขบัตร (เช่น ใบภาษาอังกฤษ) และอ่านชื่อไม่ได้ = ลายเซ็นท้ายใบ ไม่ใช่คน
            if norm(first) in HEADER_CELLS and not last and len(digits(id_no)) < 10:
                continue  # หัวตารางบรรทัดที่ 2 (เช่น "สกุล" "นามสกุล") ไม่ใช่คน
            if layout.id_col >= 0 and len(digits(id_no)) < 10:
                # ใต้ตารางมีข้อความท้ายใบ (ที่อยู่ สถานที่ "พ.ศ. 2543") ที่ถูกนับเป็นแถว: ไม่มีเลขบัตรเลย และ
                # (ไม่เซ็นทั้งสองช่อง หรืออ่านชื่อไม่ได้) = ไม่ใช่คน
                # แต่ถ้าอยู่ในกรอบตารางจริงและมีทั้งชื่อ+สกุล (หรือมีเลขบัตรบางส่วน >= 5 หลัก / เลข CPA) ห้ามทิ้งแถว
                # เพราะคนจริงอาจไม่เซ็นชื่อและ OCR อ่านเลขบัตรได้ไม่ครบ 13 หลัก
                in_table = (not ys) or (y1 <= max(ys) + 8)
                is_footer_noise = any(w in row_text for w in FOOTER_STOP_WORDS)
                looks_like_real_person = in_table and not is_footer_noise and bool((first and last) or cpa_no or len(digits(id_no)) >= 6)
                handwriting = not first and not first2 and not digits(id_no) and not raw_id and "มี" in (sig_am, sig_pm) and in_table and not is_footer_noise
                if is_footer_noise:
                    continue
                if not handwriting and not looks_like_real_person and ((sig_am == "ไม่มี" and sig_pm == "ไม่มี") or not first):
                    continue
            confs = [ln["conf"] for ln in name_lines + id_lines]
            out.append({
                "หน้า": pno, "เลขบัตร (OCR)": id_no, "ชื่อ (OCR)": first, "สกุล (OCR)": last, "ชื่อ (อ่านซ้ำ)": first2, "สกุล (อ่านซ้ำ)": last2,
                "ลายเซ็นเช้า (OCR)": sig_am, "ลายเซ็นบ่าย (OCR)": sig_pm, "หมึกเช้า": ink_am, "หมึกบ่าย": ink_pm,
                "เลขบัตร (ดิบ)": "" if checksum_ok_safe(id_no) else (raw_id or digits(id_no)), "_img": row_image(gray, y0, y1),
                "ลายเซ็นรายวัน": ";".join("%s=%s@%d" % (label, sig, pno) for label, sig in slot_sigs),
                "เลข CPA (OCR)": cpa_no, "_pdate": this_page_date,
                # ตำแหน่งแถวบนหน้า (สัดส่วน 0-1 ของความสูงหน้า) ใช้ไฮไลต์แถวบนรูปหน้าในเบราว์เซอร์
                "_y0": round(max(0, y0) / page_h, 4), "_y1": round(min(page_h, y1) / page_h, 4),
                "คะแนนลายเซ็นเช้า-บ่ายเหมือนกัน (0-1)": "" if score is None else round(score, 3),
                "ความมั่นใจ OCR (0-1)": round(min(confs), 3) if confs else "",
                "หมายเหตุ": note,
            })
        except Exception as exc:  # unexpected row: skip it, keep matching rows
            print(f"page {pno}: skip row ({type(exc).__name__}: {exc})")
            continue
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


class SheetError(Exception):
    """Real, user-readable reason why a file cannot be read (shown to staff as is)."""


MAX_PAGES = 150          # มากกว่านี้ OCR นานเกินเวลาที่เว็บรอ (ประมาณ 3 วินาทีต่อหน้า)
MAX_PAGES_CHUNKED = 1000  # ส่งทีละช่วงหน้า: แต่ละคำขอสั้น จึงรับไฟล์ที่มีหน้ามากกว่าได้
MAX_PAGE_POINTS = 5000   # ด้านยาวของหน้า (point) เกินนี้ไม่ใช่กระดาษ A4/A3 ปกติ เปิดแล้วกินหน่วยความจำมาก


def check_pdf(pdf_path, max_pages=MAX_PAGES):
    """ตรวจไฟล์ก่อน OCR ถ้าเป็นไฟล์แปลก ให้บอกเหตุผลเป็นภาษาไทยแทนการล้มกลางทาง
    คืนจำนวนหน้าทั้งไฟล์"""
    try:
        doc = sc.pymupdf.open(pdf_path)
    except Exception as exc:  # noqa: BLE001
        raise SheetError("เปิดไฟล์ PDF ไม่ได้ ไฟล์อาจเสียหรือไม่ใช่ PDF จริง กรุณาตรวจไฟล์แล้วลองใหม่") from exc
    try:
        if doc.needs_pass:
            raise SheetError("ไฟล์ PDF มีรหัสผ่าน กรุณาเอารหัสผ่านออกก่อนนำเข้า")
        if doc.page_count == 0:
            raise SheetError("ไฟล์ PDF ไม่มีหน้าให้อ่าน")
        if doc.page_count > max_pages:
            raise SheetError(f"ไฟล์มี {doc.page_count} หน้า มากเกิน {max_pages} หน้า กรุณาแบ่งไฟล์แล้วนำเข้าทีละส่วน")
        for page in doc:
            if max(page.rect.width, page.rect.height) > MAX_PAGE_POINTS:
                raise SheetError(f"หน้า {page.number + 1} มีขนาดใหญ่ผิดปกติ กรุณาสแกนใหม่เป็นขนาด A4")
            if page.rect.width < 50 or page.rect.height < 50:
                raise SheetError(f"หน้า {page.number + 1} มีขนาดเล็กผิดปกติ กรุณาสแกนใหม่เป็นขนาด A4")
        return doc.page_count
    finally:
        doc.close()


def render_range(pdf_path, page_start, page_end, page_offset=0):
    """รูปขาวดำของหน้า page_start..page_end (เริ่มที่ 1, รวมหน้าสุดท้าย) คืน [(เลขหน้า, รูป), ...]
    page_offset: ไฟล์นี้เป็นส่วนที่เบราว์เซอร์ตัดมา (หน้า 1 ของไฟล์ = หน้า page_offset + 1 ของไฟล์จริง)"""
    out = []
    doc = sc.pymupdf.open(pdf_path)
    try:
        for index in range(page_start - 1, min(page_end, doc.page_count)):
            pix = doc[index].get_pixmap(dpi=sc.DPI, colorspace=sc.pymupdf.csGRAY)
            gray = sc.np.frombuffer(pix.samples, sc.np.uint8).reshape(pix.h, pix.w)
            out.append((index + 1 + page_offset, gray))
    finally:
        doc.close()
    return out


def layout_to_state(layout):
    """Layout -> dict ส่งกลับให้เบราว์เซอร์ แล้วส่งมาอีกครั้งพร้อมช่วงหน้าถัดไป (หน้าต่อที่ไม่มีหัวตารางใช้ค่านี้)"""
    if layout is None:
        return None
    return {
        "bounds": [int(x) for x in layout.bounds],
        "am": int(layout.am),
        "pm": int(layout.pm),
        "id_col": int(layout.id_col),
        "name_cols": [int(c) for c in layout.name_cols],
        "header_bottom": int(layout.header_bottom),
        "slots": [[int(c), str(label)] for c, label in layout.slots],
        "nohours": int(layout.nohours),
        "cpa_col": int(layout.cpa_col),
    }


def layout_from_state(data):
    """dict จาก layout_to_state -> Layout (ข้อมูลผิดรูปแบบ = None เหมือนเริ่มไฟล์ใหม่)"""
    if not isinstance(data, dict):
        return None
    try:
        return Layout(
            [int(x) for x in data["bounds"]],
            int(data["am"]),
            int(data["pm"]),
            int(data["id_col"]),
            [int(c) for c in data["name_cols"]],
            int(data["header_bottom"]),
            [(int(c), str(label)) for c, label in data["slots"]],
            int(data["nohours"]),
            int(data["cpa_col"]),
        )
    except (KeyError, TypeError, ValueError):
        return None


def read_pages(ocr, pages_iter, splitter, header_out, pages_out, layout, turn):
    """อ่านทีละหน้า คืน (แถวดิบ, layout ล่าสุด, การหมุนหน้าล่าสุด, จำนวนหน้าที่ข้าม, สาเหตุล่าสุด)"""
    rows = []
    skipped, last_reason = 0, ""
    for pno, gray in pages_iter:
        if gray.size == 0:
            skipped += 1
            last_reason = "หน้าว่างหรือไม่มีภาพ"
            continue
        try:
            gray, result, turn = orient_page(ocr, gray, turn)
            if pages_out is not None:
                pages_out.append(page_image(gray))
            page_rows, layout = read_page(ocr, gray, pno, layout, splitter, header_out, result)
        except Exception as exc:  # noqa: BLE001  unexpected page: skip it
            skipped += 1
            last_reason = f"{type(exc).__name__}: {exc}"
            print(f"page {pno}: skip page ({last_reason})")
            continue
        rows += page_rows
    return rows, layout, turn, skipped, last_reason


def finish_rows(rows, skipped=0, last_reason=""):
    """หลังอ่านครบทุกหน้า: แยกวันตามหน้า รวมคนเดียวกันข้ามหน้า แล้วใส่ลำดับบนใบ"""
    if not rows:
        if skipped:
            raise SheetError(f"อ่านรายชื่อจากไฟล์ไม่ได้ (ข้าม {skipped} หน้า สาเหตุล่าสุด: {last_reason})")
        raise SheetError("ไม่พบตารางรายชื่อผู้เข้าอบรมในไฟล์ (ไม่เจอหัวตาราง ลำดับ/ชื่อ-สกุล/ลายมือชื่อ) กรุณาตรวจว่าเป็นใบลงทะเบียนของหลักสูตรนี้")
    split_days_by_page(rows)
    if any(row.get("ลายเซ็นรายวัน") for row in rows):
        rows = merge_days(rows)
    for i, row in enumerate(rows, 1):
        row["ลำดับบนใบ"] = i
    return rows


def process_page_range(pdf_path, page_start, page_end, list_csv=None, ocr=None, header_out=None,
                       pages_out=None, state=None, page_offset=0):
    """อ่านเฉพาะหน้า page_start..page_end ต่อจากช่วงก่อนหน้า (state) ให้แต่ละคำขอเสร็จก่อนเว็บตัดการเชื่อมต่อ
    คืน (แถวดิบยังไม่รวมวัน, state ใหม่, จำนวนหน้าทั้งไฟล์, จำนวนหน้าที่ข้าม, สาเหตุล่าสุด)
    อ่านครบทุกช่วงแล้วให้เรียก finish_rows() กับแถวของทุกช่วงรวมกัน"""
    global _llm_failed
    if ocr is None:
        ocr = load_ocr()
    state = state if isinstance(state, dict) else {}
    if page_start + page_offset <= 1 or not state:
        _llm_failed = False  # ช่วงแรกของไฟล์: รีเซ็ต เหมือน process_pdf
        state = {}
    else:
        _llm_failed = bool(state.get("llm_failed"))
    SHEET["latin_names"] = bool(state.get("latin_names"))
    layout = layout_from_state(state.get("layout"))
    turn = int(state.get("turn") or 0)
    splitter = NameSplitter(list_csv)
    total = check_pdf(pdf_path, MAX_PAGES_CHUNKED)
    try:
        pages_iter = render_range(pdf_path, page_start, page_end, page_offset)
    except MemoryError:
        raise SheetError("ไฟล์ใหญ่เกินกว่าที่เครื่อง OCR จะเปิดได้ กรุณาแบ่งไฟล์ให้เล็กลงแล้วลองใหม่")
    except Exception as exc:  # noqa: BLE001
        raise SheetError("เปิดไฟล์ PDF ไม่ได้ ไฟล์อาจเสียหรือมีรหัสผ่าน กรุณาตรวจไฟล์แล้วลองใหม่") from exc
    rows, layout, turn, skipped, last_reason = read_pages(ocr, pages_iter, splitter, header_out, pages_out,
                                                         layout, turn)
    new_state = {
        "layout": layout_to_state(layout),
        "turn": int(turn),
        "latin_names": bool(SHEET["latin_names"]),
        "llm_failed": bool(_llm_failed),
    }
    return rows, new_state, total, skipped, last_reason


def process_pdf(pdf_path, list_csv=None, ocr=None, header_out=None, pages_out=None):
    """OCR ทั้งไฟล์ คืนค่า list ของ dict ตามคอลัมน์ OUT_COLUMNS (ใช้ทั้งจาก command line และ ocr_api.py)
    header_out: ถ้าส่ง list มา จะเติมบรรทัดหัวกระดาษ (ชื่อหลักสูตร หน่วยงาน วันที่) ให้
    pages_out: ถ้าส่ง list มา จะเติมรูปแต่ละหน้า (JPEG base64) ให้"""
    if ocr is None:
        ocr = load_ocr()
    global _llm_failed
    _llm_failed = False  # รีเซ็ตต่อไฟล์ เผื่อ Bifrost/Ollama สะดุดชั่วคราวในไฟล์ก่อนหน้า
    splitter = NameSplitter(list_csv)
    SHEET["latin_names"] = False
    check_pdf(pdf_path)
    try:
        pages_iter = list(enumerate(sc.render(pdf_path), 1))
    except MemoryError:
        raise SheetError("ไฟล์ใหญ่เกินกว่าที่เครื่อง OCR จะเปิดได้ กรุณาแบ่งไฟล์ให้เล็กลงแล้วลองใหม่")
    except Exception as exc:  # noqa: BLE001
        raise SheetError("เปิดไฟล์ PDF ไม่ได้ ไฟล์อาจเสียหรือมีรหัสผ่าน กรุณาตรวจไฟล์แล้วลองใหม่") from exc
    if not pages_iter:
        raise SheetError("ไฟล์ PDF ไม่มีหน้าให้อ่าน")
    rows, _layout, _turn, skipped, last_reason = read_pages(ocr, pages_iter, splitter, header_out, pages_out,
                                                           None, 0)
    return finish_rows(rows, skipped, last_reason)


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
