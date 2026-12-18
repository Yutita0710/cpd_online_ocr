"""OCR proxy: ตัวกลางระหว่างเซิร์ฟเวอร์ eservice กับ worker OCR

eservice (PHP, cpd_ocr_run.php)  --X-Api-Key ของ proxy-->  proxy (ไฟล์นี้)  --X-Api-Key ของ worker-->  worker (ocr_api.py)

เครื่อง proxy ต้องเป็นเครื่องที่ต่อ worker ได้ และ eservice ต่อเครื่อง proxy ได้
ไฟล์นี้ใช้ Python 3.6 ขึ้นไป ไม่ต้องติดตั้งแพ็กเกจเพิ่ม

เรียก:  POST /ocr     header X-Api-Key (ของ proxy)   body เหมือน ocr_api.py (course_code, pdf_base64, people)
        GET  /health  header X-Api-Key (ของ proxy)   -> {"ok": true, "worker": true/false}
proxy ส่ง body ต่อให้ worker ตามเดิม แล้วคืนรหัส HTTP กับ JSON ของ worker กลับไปทั้งหมด

ตั้งค่าด้วย environment
  PROXY_API_KEY      กุญแจที่ eservice ใช้เรียก proxy (16 ตัวขึ้นไป) ต้องตั้ง
  WORKER_URL         ที่อยู่ OCR ของ worker เช่น https://worker-ocr.tfac.or.th/ocr หรือ http://<IP>:8765/ocr ต้องตั้ง
  WORKER_API_KEY     กุญแจของ worker (OCR_API_KEY ฝั่ง ocr_api.py) ต้องตั้ง
  PROXY_ALLOWED_IPS  IP ของเซิร์ฟเวอร์ eservice ที่เรียกได้ คั่นด้วยจุลภาค (ว่าง = ทุก IP ไม่แนะนำ)
  PROXY_HOST         ค่าเริ่มต้น 0.0.0.0
  PROXY_PORT         ค่าเริ่มต้น 8780
  WORKER_TIMEOUT     วินาที ค่าเริ่มต้น 900

เปิด:  set PROXY_API_KEY=... && set WORKER_URL=... && set WORKER_API_KEY=... && python ocr_proxy.py

ความปลอดภัย: ไม่เก็บไฟล์ ไม่บันทึกเนื้อหาไฟล์หรือเลขบัตรลง log (บันทึกเฉพาะ IP ขนาด และเวลา)
"""
import hmac
import json
import os
import sys
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PROXY_API_KEY = os.environ.get("PROXY_API_KEY", "")
WORKER_URL = os.environ.get("WORKER_URL", "")
WORKER_API_KEY = os.environ.get("WORKER_API_KEY", "")
ALLOWED_IPS = {ip.strip() for ip in os.environ.get("PROXY_ALLOWED_IPS", "").split(",") if ip.strip()}
HOST = os.environ.get("PROXY_HOST", "0.0.0.0")
PORT = int(os.environ.get("PROXY_PORT", "8780"))
WORKER_TIMEOUT = int(os.environ.get("WORKER_TIMEOUT", "900"))
MAX_BODY = 45 * 1024 * 1024  # เท่ากับ ocr_api.py


def log(message):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), message, flush=True)


def worker_health_url():
    """ที่อยู่ /health ของ worker (เปลี่ยนท้าย /ocr เป็น /health)"""
    base = WORKER_URL.rstrip("/")
    if base.endswith("/ocr"):
        base = base[: -len("/ocr")]
    return base + "/health"


class Handler(BaseHTTPRequestHandler):
    def send_json(self, status, data):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_raw(status, body)

    def send_raw(self, status, body):
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def allowed(self):
        ip = self.client_address[0]
        if ALLOWED_IPS and ip not in ALLOWED_IPS:
            log("ปฏิเสธ IP " + ip)
            self.send_json(403, {"ok": False, "error": "ip not allowed"})
            return False
        key = self.headers.get("X-Api-Key", "")
        if not hmac.compare_digest(key, PROXY_API_KEY):
            log("API key ไม่ถูกต้องจาก " + ip)
            self.send_json(401, {"ok": False, "error": "invalid api key"})
            return False
        return True

    def call_worker(self, url, body=None, timeout=WORKER_TIMEOUT):
        """ส่งต่อให้ worker คืน (รหัส HTTP, body เป็น bytes) ถ้าต่อไม่ได้คืน (502, JSON อธิบาย)"""
        headers = {"X-Api-Key": WORKER_API_KEY}
        if body is not None:
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url, data=body, headers=headers, method="POST" if body is not None else "GET")
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as e:
            # worker ตอบรหัสผิดพลาดมา (เช่น 422 ไฟล์ไม่ถูกต้อง, 500) ส่งต่อให้ผู้เรียกอ่านข้อความเอง
            return e.code, e.read()
        except (urllib.error.URLError, OSError) as e:
            log("ต่อ worker ไม่ได้: " + str(e))
            message = "proxy ต่อ worker ไม่ได้: " + str(getattr(e, "reason", e))
            return 502, json.dumps({"ok": False, "error": message}, ensure_ascii=False).encode("utf-8")

    def do_GET(self):
        if self.path != "/health":
            self.send_json(404, {"ok": False, "error": "not found"})
            return
        if not self.allowed():
            return
        status, _ = self.call_worker(worker_health_url(), timeout=10)
        self.send_json(200, {"ok": True, "worker": status == 200})

    def do_POST(self):
        if self.path != "/ocr":
            self.send_json(404, {"ok": False, "error": "not found"})
            return
        if not self.allowed():
            return
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > MAX_BODY:
            self.send_json(413, {"ok": False, "error": "file too large or empty"})
            return
        body = self.rfile.read(length)
        started = time.time()
        status, reply = self.call_worker(WORKER_URL, body)
        log("OCR จาก %s: ส่ง %d ไบต์ รับ %d ไบต์ HTTP %d ใช้ %.1f วินาที"
            % (self.client_address[0], len(body), len(reply), status, time.time() - started))
        self.send_raw(status, reply)

    def log_message(self, fmt, *args):
        pass  # ไม่ใช้ log ของ http.server (ใช้ log() แทน)


def main():
    if len(PROXY_API_KEY) < 16:
        sys.exit("ต้องตั้ง PROXY_API_KEY อย่างน้อย 16 ตัวอักษร")
    if not WORKER_URL or not WORKER_API_KEY:
        sys.exit("ต้องตั้ง WORKER_URL และ WORKER_API_KEY")
    if not ALLOWED_IPS:
        log("คำเตือน: ยังไม่ได้ตั้ง PROXY_ALLOWED_IPS ใครก็เรียกได้ถ้ามี key")
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    log("OCR proxy พร้อมที่ http://%s:%d -> %s" % (HOST, PORT, WORKER_URL))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log("ปิด OCR proxy")


if __name__ == "__main__":
    main()
