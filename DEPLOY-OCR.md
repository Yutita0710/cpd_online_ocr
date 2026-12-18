# วิธีติดตั้งและเชื่อมต่อ OCR (eservice -> tools -> worker)

เอกสารนี้อธิบายการย้ายตัวอ่านใบลงทะเบียน (OCR) ไปไว้เครื่อง GPU และให้เว็บ eservice เรียกใช้ผ่านเครื่อง tools

## 1. ภาพรวม

```
เบราว์เซอร์เจ้าหน้าที่ --HTTPS--> tools (nginx) --ในเครือข่าย--> worker (Docker cpd-ocr, เครื่อง GPU)
```

| ส่วน | หน้าที่ |
|---|---|
| eservice (UIH) | หน้าเว็บ OCR ไฟล์ `cpd_online/admin_OCR/ocr_modal.php` |
| tools | ส่งต่อคำขอ `/ocr` ไป worker (nginx) |
| worker | รัน `ocr_api.py` ใน Docker อ่านไฟล์ PDF แล้วตอบเป็น JSON |

หน้า OCR เรียกจากเบราว์เซอร์ ผ่านค่า `OCR_BROWSER_URL` ดังนั้นเบราว์เซอร์ต้องเข้า tools ได้

## 2. ไฟล์ที่ต้องใช้บน worker

จากโฟลเดอร์ `cpd_proto`:
- `Dockerfile`, `requirements-ocr.txt`
- `ocr_api.py`, `ocr_sheet.py`, `sigcheck.py`, `evalsig.py`
- `models/OpenThai2.2-OCR-Text/`

## 3. เข้าเครื่องด้วย SSH (Windows)

เครื่อง `192.168.20.6` ใช้พอร์ต 6262 และกุญแจ `.pem`

```
ssh -p 6262 -i C:\Users\Yutita.ka\ssh\yutita.ka.pem yutita.ka@192.168.20.6
```

- ไม่ต้องพิมพ์เครื่องหมาย `<` `>` ในคำสั่ง
- ครั้งแรกจะถามยืนยันเครื่อง ให้พิมพ์ `yes`
- ขึ้น `UNPROTECTED PRIVATE KEY FILE`: รัน `icacls C:\Users\Yutita.ka\ssh\yutita.ka.pem /inheritance:r /grant:r "$($env:USERNAME):R"`
- ขึ้น `Permission denied (publickey)`: ให้ผู้ดูแลเพิ่มไฟล์ `yutita.ka.pem.pub` (ส่งเฉพาะไฟล์ .pub)
- ห้ามส่งไฟล์ `.pem` และ `.ppk` ให้ใคร
- FTP ใช้ส่งไฟล์ได้อย่างเดียว รันคำสั่ง Docker หรือ nginx ไม่ได้

## 4. ขั้นตอนติดตั้ง

### ข้อ 1: อัปเดตโค้ดบน worker
1. คัดลอกไฟล์ในข้อ 2 ไปที่เครื่อง worker
2. รัน `docker build -t cpd-ocr .` ในโฟลเดอร์ที่มี `Dockerfile`
3. ตรวจ: `docker images cpd-ocr` ต้องเห็นเวลาใหม่

### ข้อ 2: รัน worker
```
docker rm -f cpd-ocr
docker run -d --name cpd-ocr --restart unless-stopped -p 8765:8765 \
  -e OCR_ALLOWED_ORIGINS=https://eservice.tfac.or.th,https://dev-eservice.tfac.or.th cpd-ocr
```
ตรวจ: `docker logs cpd-ocr` ต้องเห็น "OCR API พร้อม"

ตัวแปรที่ตั้งได้:

| ตัวแปร | ความหมาย |
|---|---|
| `OCR_ALLOWED_ORIGINS` | โดเมนเว็บที่เบราว์เซอร์เรียกได้ ต้องตรงตัวอักษร ไม่ตรงจะได้ 403 |
| `OCR_API_KEY` | รหัสสำหรับให้ PHP เรียก (อย่างน้อย 16 ตัว) |
| `OCR_ALLOWED_IPS` | IP ที่เรียกด้วยรหัสได้ |

### ข้อ 3: ให้ tools เข้า worker ได้
บน tools รัน `curl -i http://<IP worker>:8765/ocr`
- ได้ 404 หรือ 405: ผ่าน
- timeout: firewall ปิด ให้เปิดพอร์ต 8765 เฉพาะ IP ของ tools
- connection refused: Docker บน worker ไม่ได้รัน

### ข้อ 4: ตั้ง nginx บน tools
ติดตั้ง: `sudo apt update && sudo apt install -y nginx`

สร้างไฟล์ `sudo nano /etc/nginx/conf.d/ocr-proxy.conf`:
```
server {
    listen 443 ssl;
    server_name tools.tfac.or.th;

    ssl_certificate     <พาธใบรับรอง>;
    ssl_certificate_key <พาธกุญแจ>;

    client_max_body_size 50m;

    location = /ocr {
        proxy_pass http://<IP worker>:8765/ocr;
        proxy_read_timeout 900s;
        proxy_send_timeout 900s;
    }
}
```
จากนั้น:
```
sudo nginx -t
sudo nginx -s reload
```
ต้องเห็น `syntax is ok` ถ้ายังไม่เคยเปิด nginx ใช้ `sudo systemctl enable --now nginx`

ย้อนกลับ: `sudo rm /etc/nginx/conf.d/ocr-proxy.conf` แล้ว `sudo nginx -s reload`

### ข้อ 5: ชี้หน้าเว็บมาที่ tools
แก้ `cpd_online/admin_OCR/ocr_config.php`:
```php
define('OCR_BROWSER_URL', 'https://tools.tfac.or.th/ocr');
```
อัปโหลดไฟล์นี้ขึ้น eservice

### ข้อ 6: ทดสอบ
อัปโหลด `file_ref_69-06-115-004-01.pdf` ผลที่ถูกต้องคือได้ 72 แถว

## 5. วิธีตรวจเมื่อมีปัญหา

| ตรวจ | คำสั่ง | ผลที่ถูกต้อง |
|---|---|---|
| nginx ทำงาน | `sudo systemctl status nginx` | `active (running)` |
| ตั้งค่าถูก | `sudo nginx -t` | `syntax is ok` |
| tools เข้า worker | `curl -i http://<IP worker>:8765/ocr` | 404 หรือ 405 |
| worker รันอยู่ | `docker ps` และ `docker logs --tail 30 cpd-ocr` | `Up` และมี "OCR API พร้อม" |
| เส้นทางผ่าน tools | `curl -i https://tools.tfac.or.th/ocr` | 404 หรือ 405 |
| log ตอนอัปโหลด | `sudo tail -f /var/log/nginx/error.log` และ `docker logs -f cpd-ocr` | ดูบรรทัดที่ขึ้นตอนเกิดปัญหา |

รหัสที่พบบ่อย:

| รหัส | สาเหตุ | ทางแก้ |
|---|---|---|
| 403 | `OCR_ALLOWED_ORIGINS` ไม่มีโดเมนเว็บ | เพิ่มโดเมน แล้วรัน worker ใหม่ |
| 413 | ไฟล์ใหญ่เกิน | เพิ่ม `client_max_body_size` |
| 422 | ไฟล์อ่านไม่ได้ (เสียหาย หรือไม่ใช่ใบลงทะเบียน) | ข้อความบนหน้าจอบอกสาเหตุ ให้เปลี่ยนไฟล์ |
| 500 "ocr failed" | worker ยังเป็นโค้ดเก่า | ทำข้อ 1 และ 2 ใหม่ |
| 502 | tools เรียก worker ไม่ได้ | ตรวจ IP, firewall, Docker |
| 504 / 524 | ใช้เวลานานเกินกำหนด | เพิ่ม `proxy_read_timeout` (Cloudflare จำกัด 100 วินาที) |

`ERR_BLOCKED_BY_CLIENT` ในหน้า console เป็นของ Cloudflare ที่ตัวบล็อกโฆษณาบล็อก ไม่เกี่ยวกับ OCR

## 6. ข้อควรระวัง

- ไฟล์ใบลงทะเบียนมีเลขบัตรประชาชน อย่าเปิดพอร์ต 8765 ให้ทั้งอินเทอร์เน็ต
- ตั้ง `OCR_ALLOWED_ORIGINS` เสมอ
- ถ้าให้ PHP เรียกเอง (แบบ B) ให้ตั้ง `OCR_BROWSER_URL` เป็น `''` และใช้ `OCR_API_URL`, `OCR_API_KEY` แต่หน้า modal ปัจจุบันยังไม่รองรับทางนี้
- ถ้า eservice เข้า worker ตรงไม่ได้ (คนละเครือข่าย) ทางเลือกอื่นคือ Cloudflare Tunnel หรือ VPN

## 7. สิ่งที่แก้ในโค้ด (รอบนี้)

- `sigcheck.py`: ช่องว่างหรือเล็กเกินไม่ทำให้ error (เดิมขึ้น `boxFilter`)
- `ocr_sheet.py`: แถวหรือหน้าที่อ่านไม่ได้จะถูกข้าม และแจ้งสาเหตุจริงถ้าอ่านไม่ได้เลย
- `ocr_api.py`: ตอบข้อความภาษาไทยตามสาเหตุจริง แทน "ocr failed"
