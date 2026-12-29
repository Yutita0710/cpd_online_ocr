"""OCR API สำหรับให้ PHP บน server เรียกมาที่เครื่องนี้ (ทางที่ 2)

รับ:  POST /ocr   header X-Api-Key, body JSON
        {"course_code": "69-06-001-1155-01",
         "pdf_base64": "<ไฟล์ PDF เข้ารหัส base64>",
         "people": [{"first_name": "...", "last_name": "..."}, ...]}   (ไม่ใส่ก็ได้)
ส่งกลับ: {"ok": true, "rows": [...คอลัมน์เดียวกับชีต 3_ผล_OCR...], "pages_seconds": 9.1}
      GET /health  -> {"ok": true}

เรียกได้ 2 แบบ
  ทางที่ 1  เบราว์เซอร์ในเครื่องนี้เรียก http://127.0.0.1:8765/ocr จากหน้าเว็บ admin_OCR
            ต้องมี header Origin อยู่ใน OCR_ALLOWED_ORIGINS (ไม่ใช้ API key เพราะเบราว์เซอร์เก็บความลับไม่ได้)
  ทางที่ 2  PHP บน server เรียกมา (ไม่มี Origin) ต้องส่ง X-Api-Key ให้ตรง OCR_API_KEY

ตั้งค่าผ่าน environment
  OCR_ALLOWED_ORIGINS  เว็บที่ยอมให้เรียกจากเบราว์เซอร์ คั่นด้วยจุลภาค เช่น "https://dev-eservice.tfac.or.th"
  OCR_API_KEY          รหัสลับสำหรับทางที่ 2 (อย่างน้อย 16 ตัว) ไม่ใส่ = ปิดทางที่ 2
  OCR_ALLOWED_IPS      IP ที่ยอมให้เรียกในทางที่ 2 คั่นด้วยจุลภาค (ไม่ใส่ = ทุก IP)
  OCR_HOST             ค่าเริ่มต้น 127.0.0.1 (เครื่องนี้เท่านั้น) ใน Docker ใช้ 0.0.0.0 แต่เปิด port แค่ 127.0.0.1
  OCR_PORT             ค่าเริ่มต้น 8765

ความปลอดภัย
  - ไฟล์ PDF และรายชื่อเก็บในโฟลเดอร์ชั่วคราว ลบทันทีหลัง OCR
  - log ไม่บันทึกชื่อหรือเลขบัตร บันทึกแค่ รหัสหลักสูตร IP จำนวนแถว และเวลา
  - OCR ทีละไฟล์ (มีคิวในตัว) กันเครื่องแรมเต็ม

ใช้:  set OCR_API_KEY=xxxx && python ocr_api.py
"""
import base64
import csv
import hmac
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import ocr_sheet
import ocr_text

API_KEY = os.environ.get("OCR_API_KEY", "")
ALLOWED_ORIGINS = {o.strip().rstrip("/") for o in os.environ.get("OCR_ALLOWED_ORIGINS", "").split(",") if o.strip()}
ALLOWED_IPS = {ip.strip() for ip in os.environ.get("OCR_ALLOWED_IPS", "").split(",") if ip.strip()}
HOST = os.environ.get("OCR_HOST", "127.0.0.1")
PORT = int(os.environ.get("OCR_PORT", "8765"))
MAX_BODY = 45 * 1024 * 1024          # PDF 30 MB หลังเข้ารหัส base64 ใหญ่ขึ้นประมาณ 1.37 เท่า
# หลักสูตร E-learning มี "-E" ต่อท้าย (เช่น 69-06-228-009-04-E) ต้องรับด้วย ไม่อย่างนั้นอ่านหลักฐาน E-learning ไม่ได้ (HTTP 400)
COURSE_CODE = re.compile(r"^\d{2}-\d{2}-\d{3}-\d{3,4}-\d{2}(-E)?$", re.IGNORECASE)

MAX_CHUNK_PAGES = 40                 # ส่งทีละช่วงหน้า: ครั้งละไม่เกินนี้ (ประมาณ 3.5 วินาทีต่อหน้า ต้องเสร็จก่อน 100 วินาที)

OCR_LOCK = threading.Lock()          # OCR ทีละไฟล์
OCR_ENGINE = None


def log(message):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), message, flush=True)


class Handler(BaseHTTPRequestHandler):
    def cors_headers(self):
        """ส่ง header CORS เฉพาะเว็บที่อนุญาต (เว็บอื่นเรียก 127.0.0.1 แล้วอ่านผลไม่ได้)"""
        origin = (self.headers.get("Origin") or "").rstrip("/")
        if origin and origin in ALLOWED_ORIGINS:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Methods", "POST, GET, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            # Chrome: หน้า https สาธารณะเรียก 127.0.0.1 ต้องได้คำตอบนี้ (Private Network Access)
            self.send_header("Access-Control-Allow-Private-Network", "true")

    def send_json(self, status, data):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.cors_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        """preflight จากเบราว์เซอร์"""
        origin = (self.headers.get("Origin") or "").rstrip("/")
        if origin not in ALLOWED_ORIGINS:
            log(f"ปฏิเสธ preflight จาก {origin or '-'}")
            self.send_response(403)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(204)
        self.cors_headers()
        self.send_header("Access-Control-Max-Age", "600")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def allowed(self):
        origin = (self.headers.get("Origin") or "").rstrip("/")
        if origin and len(API_KEY) >= 16:
            # ทางที่ 1: เรียกจากเบราว์เซอร์ ต้องมาจากเว็บที่อนุญาต
            if origin in ALLOWED_ORIGINS:
                return True
            log(f"ปฏิเสธ Origin {origin}")
            self.send_json(403, {"ok": False, "error": "origin not allowed"})
            return False
        # ทางที่ 2: เรียกจาก server ต้องมี API key
        if len(API_KEY) < 16:
            return True  # ไม่ตั้ง OCR_API_KEY = เปิดให้เรียกได้โดยไม่ต้องใช้ key (ชั่วคราว)
        ip = self.client_address[0]
        if ALLOWED_IPS and ip not in ALLOWED_IPS:
            log(f"ปฏิเสธ IP {ip}")
            self.send_json(403, {"ok": False, "error": "ip not allowed"})
            return False
        key = self.headers.get("X-Api-Key", "")
        if not hmac.compare_digest(key, API_KEY):
            log(f"API key ไม่ถูกต้อง จาก {ip}")
            self.send_json(401, {"ok": False, "error": "invalid api key"})
            return False
        return True

    def do_GET(self):
        if self.path != "/health":
            self.send_json(404, {"ok": False, "error": "not found"})
            return
        # /health เปิดให้ทุกคนดูได้ ไม่ต้องใช้ key (ตอบแค่ ok ไม่มีข้อมูลอื่น)
        self.send_json(200, {"ok": True})

    def do_POST(self):
        if self.path != "/ocr":
            self.send_json(404, {"ok": False, "error": "not found"})
            return
        if not self.allowed():
            return
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > MAX_BODY:
            self.send_json(413, {"ok": False, "error": "ไฟล์ว่างหรือใหญ่เกิน 30 MB กรุณาแบ่งไฟล์ให้เล็กลง"})
            return
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"))
            if not isinstance(data, dict):
                raise TypeError("body is not an object")
            course_code = str(data.get("course_code", ""))
            mode = str(data.get("mode", ""))  # "text" = อ่านข้อความทั้งหน้า (Online / E-learning)
            pdf = base64.b64decode(data.get("pdf_base64", ""), validate=True)
            people = data.get("people") or []
            if not isinstance(people, list):
                people = []
            # ส่งทีละช่วงหน้า: page_start..page_end (เริ่มที่ 1) ไม่ส่ง = อ่านทั้งไฟล์ในคำขอเดียวเหมือนเดิม
            page_start = int(data.get("page_start") or 0)
            page_end = int(data.get("page_end") or 0)
            # page_offset > 0 = เบราว์เซอร์ตัด PDF มาเฉพาะช่วงนี้ (หน้า 1 ของไฟล์ที่ส่งมา = หน้า page_offset + 1 ของไฟล์จริง)
            page_offset = int(data.get("page_offset") or 0)
        except (ValueError, TypeError):
            self.send_json(400, {"ok": False, "error": "ข้อมูลที่ส่งมาไม่ถูกต้อง (ไฟล์อาจส่งมาไม่ครบ) กรุณาลองใหม่"})
            return
        if not COURSE_CODE.match(course_code):
            self.send_json(400, {"ok": False, "error": "รหัสหลักสูตรไม่ถูกต้อง"})
            return
        if mode == "merge":
            self.merge_rows(course_code, data)
            return
        chunked = page_start > 0
        if chunked and (page_end < page_start or page_end - page_start + 1 > MAX_CHUNK_PAGES
                        or page_offset < 0 or page_offset >= page_start):
            self.send_json(400, {"ok": False, "error": f"ช่วงหน้าไม่ถูกต้อง (ครั้งละไม่เกิน {MAX_CHUNK_PAGES} หน้า)"})
            return
        # เลขหน้าในไฟล์ที่ส่งมา (ไฟล์ที่ตัดมาแล้ว = เริ่มที่ 1)
        local_start = page_start - page_offset
        local_end = page_end - page_offset
        if not pdf.startswith(b"%PDF-"):
            self.send_json(400, {"ok": False, "error": "ไฟล์นี้ไม่ใช่ PDF จริง (อาจเป็นรูปหรือไฟล์อื่นที่เปลี่ยนชื่อเป็น .pdf)"})
            return

        work = tempfile.mkdtemp(prefix="cpd_ocr_")
        try:
            pdf_path = os.path.join(work, "input.pdf")
            with open(pdf_path, "wb") as f:
                f.write(pdf)
            list_path = None
            if people:
                list_path = os.path.join(work, "people.csv")
                with open(list_path, "w", newline="", encoding="utf-8-sig") as f:
                    writer = csv.writer(f)
                    writer.writerow(["first_name", "last_name"])
                    for person in people:
                        if not isinstance(person, dict):
                            continue
                        writer.writerow([str(person.get("first_name", "")), str(person.get("last_name", ""))])
            started = time.time()
            if chunked and mode == "text":
                with OCR_LOCK:
                    text_pages, total = ocr_text.process_text_range(pdf_path, OCR_ENGINE, local_start, local_end,
                                                                    page_offset)
                total += page_offset
                seconds = round(time.time() - started, 1)
                log(f"OCR text {course_code} หน้า {page_start}-{page_end}/{total}: {len(text_pages)} หน้า {seconds} วินาที")
                self.send_json(200, {"ok": True, "mode": "text", "text_pages": text_pages, "page_count": total,
                                     "seconds": seconds})
                return
            if chunked:
                state = data.get("state")
                with OCR_LOCK:
                    header = []
                    pages = []
                    rows, state, total, skipped, last_reason = ocr_sheet.process_page_range(
                        pdf_path, local_start, local_end, list_path, OCR_ENGINE, header, pages, state, page_offset)
                total += page_offset
                seconds = round(time.time() - started, 1)
                log(f"OCR {course_code} หน้า {page_start}-{page_end}/{total}: {len(rows)} แถว {seconds} วินาที")
                # แถวยังไม่รวมวัน / ไม่มีลำดับบนใบ เบราว์เซอร์รวมทุกช่วงแล้วส่ง mode=merge
                self.send_json(200, {"ok": True, "rows": rows, "header": header[:300], "pages": pages,
                                     "page_count": total, "state": state, "skipped": skipped,
                                     "last_reason": last_reason, "seconds": seconds})
                return
            if mode == "text":
                # หนังสือยืนยันรายชื่อ / หนังสือรับรอง ที่เป็นภาพสแกน: ข้อความ + ตำแหน่งบรรทัด ไม่ผ่านการอ่านใบลงทะเบียน
                with OCR_LOCK:
                    text_pages = ocr_text.process_text(pdf_path, OCR_ENGINE)
                seconds = round(time.time() - started, 1)
                log(f"OCR text {course_code} จาก {self.client_address[0]}: {len(text_pages)} หน้า {seconds} วินาที")
                self.send_json(200, {"ok": True, "mode": "text", "text_pages": text_pages, "seconds": seconds})
                return
            with OCR_LOCK:
                header = []  # บรรทัดหัวกระดาษ ใช้เทียบหน่วยงาน / หลักสูตร / วันที่
                pages = []   # รูปแต่ละหน้า ให้หน้าต่างตรวจแสดงใบพร้อมไฮไลต์แถว
                rows = ocr_sheet.process_pdf(pdf_path, list_path, OCR_ENGINE, header, pages)
            seconds = round(time.time() - started, 1)
            log(f"OCR {course_code} จาก {self.client_address[0]}: {len(rows)} แถว {seconds} วินาที")
            self.send_json(200, {"ok": True, "rows": rows, "header": header[:300], "pages": pages,
                                 "seconds": seconds})
        except ocr_sheet.SheetError as e:
            log(f"OCR {course_code} file problem: {e}")
            self.send_json(422, {"ok": False, "error": str(e)})
        except MemoryError:
            log(f"OCR {course_code} out of memory")
            self.send_json(500, {"ok": False, "error": "หน่วยความจำของเครื่อง OCR ไม่พอ กรุณาแบ่งไฟล์ให้เล็กลงแล้วลองใหม่"})
        except Exception as e:  # noqa: BLE001  keep the real cause in the log
            log(f"OCR {course_code} ผิดพลาด: {type(e).__name__}: {e}")
            self.send_json(500, {"ok": False, "error": "OCR อ่านไฟล์ไม่สำเร็จ (" + type(e).__name__ + ") ดู log ของเครื่อง OCR"})
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def merge_rows(self, course_code, data):
        """รวมแถวของทุกช่วงหน้า (แยกวันตามหน้า รวมคนเดียวกัน ใส่ลำดับบนใบ) ไม่ต้องส่ง PDF มา"""
        rows = data.get("rows")
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            self.send_json(400, {"ok": False, "error": "ข้อมูลแถวที่ส่งมารวมไม่ถูกต้อง"})
            return
        try:
            skipped = int(data.get("skipped") or 0)
            last_reason = str(data.get("last_reason") or "")
            merged = ocr_sheet.finish_rows(rows, skipped, last_reason)
        except ocr_sheet.SheetError as e:
            self.send_json(422, {"ok": False, "error": str(e)})
            return
        except (KeyError, TypeError, ValueError) as e:
            log(f"OCR merge {course_code} ผิดพลาด: {type(e).__name__}: {e}")
            self.send_json(400, {"ok": False, "error": "ข้อมูลแถวที่ส่งมารวมไม่ครบ (" + type(e).__name__ + ")"})
            return
        log(f"OCR merge {course_code}: {len(rows)} -> {len(merged)} แถว")
        self.send_json(200, {"ok": True, "rows": merged})

    def log_message(self, fmt, *args):
        pass  # ไม่ใช้ log ของ http.server (ใช้ log() แทน)


def main():
    global OCR_ENGINE
    if False:  # ปิดชั่วคราว: ไม่บังคับตั้ง key หรือ origin
        sys.exit("ต้องตั้ง OCR_ALLOWED_ORIGINS (ทางที่ 1) หรือ OCR_API_KEY อย่างน้อย 16 ตัว (ทางที่ 2) ก่อนเปิด API")
    if API_KEY and len(API_KEY) < 16:
        sys.exit("OCR_API_KEY ต้องยาวอย่างน้อย 16 ตัวอักษร")
    log("กำลังโหลดโมเดล OCR ...")
    OCR_ENGINE = ocr_sheet.load_ocr()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    log(f"OCR API พร้อมที่ http://{HOST}:{PORT}")
    log("เว็บที่เรียกจากเบราว์เซอร์ได้: " + (", ".join(sorted(ALLOWED_ORIGINS)) or "ไม่มี"))
    if len(API_KEY) >= 16:
        log("ทางที่ 2 (API key) เปิด, IP ที่อนุญาต: " + (", ".join(sorted(ALLOWED_IPS)) or "ทุก IP"))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log("ปิด OCR API")


if __name__ == "__main__":
    main()
