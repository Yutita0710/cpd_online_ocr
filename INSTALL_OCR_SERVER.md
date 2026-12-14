# คู่มือติดตั้ง OCR (cpd_proto) บนเครื่อง 10.10.27.99

เป้าหมาย: ให้เจ้าหน้าที่ทุกเครื่องใช้ OCR ตัวเดียวกันบน 10.10.27.99
ไม่ต้องติดตั้ง Docker ทุกเครื่องเหมือนตอนนี้

```
เบราว์เซอร์เจ้าหน้าที่ (หน้า https://dev-eservice.tfac.or.th/cpd_online_ocr/admin_OCR/...)
   │  ส่ง PDF ผ่าน HTTPS
   ▼
10.10.27.99 : HTTPS (Caddy หรือ nginx)  ──►  127.0.0.1:8765  Docker cpd-ocr (ocr_api.py + OpenThai)
   │  ตอบผล OCR (JSON)
   ▼
เบราว์เซอร์ส่งผล OCR ต่อให้ PHP (cpd_ocr_api.php) เทียบกับฐานข้อมูล
```

> ข้อสำคัญ
> - พอร์ต 11434 บนเครื่องนี้คือ Ollama (ตอบ `{"version":"0.40.21"}`) **OCR ไม่ได้ใช้ Ollama** ใช้พอร์ตของตัวเอง (8765) ติดตั้งคู่กันได้ ไม่ชนกัน
> - หน้าเว็บเป็น **HTTPS** เบราว์เซอร์จึงไม่ยอมเรียก `http://10.10.27.99:8765` (mixed content) **ต้องมี HTTPS ที่เครื่องนี้** (ขั้นที่ 5)
> - PDF มีเลขบัตรประชาชน ให้เปิดพอร์ตเฉพาะวงเครือข่ายเจ้าหน้าที่ และห้ามคัดลอกไฟล์ผลทดสอบไปเครื่องนี้

---

## 0. สิ่งที่ต้องเตรียม (ถาม IT)

| รายการ | ใช้ทำอะไร |
|---|---|
| สิทธิ์ admin / sudo บน 10.10.27.99 | ติดตั้ง Docker และเปิดพอร์ต |
| Docker (Linux: Docker Engine, Windows: Docker Desktop) | รัน OCR |
| ชื่อเครื่องใน DNS ภายใน เช่น `ocr-dev.tfac.or.th` → 10.10.27.99 | ใช้กับใบรับรอง HTTPS |
| ใบรับรอง (certificate) ของชื่อนั้น ที่เครื่องเจ้าหน้าที่เชื่อถือ | HTTPS (เช่น wildcard `*.tfac.or.th` หรือ CA ภายใน) |
| พอร์ต HTTPS ที่จะใช้ เช่น 8443 และวงเครือข่ายเจ้าหน้าที่ที่อนุญาต | firewall |
| RAM ว่าง ~1 GB, CPU 4 core ขึ้นไป | OCR ใช้ CPU อย่างเดียว ไม่ต้องมีการ์ดจอ |

ตรวจ OS ของเครื่องก่อน: Linux `cat /etc/os-release` / Windows `winver`

---

## 1. คัดลอกไฟล์ไปเครื่อง 10.10.27.99

คัดลอก **เฉพาะ** ไฟล์เหล่านี้ (โฟลเดอร์ปลายทางตัวอย่าง `/opt/cpd-ocr` หรือ `C:\cpd-ocr`):

```
Dockerfile
.dockerignore
requirements-ocr.txt
ocr_api.py
ocr_sheet.py
sigcheck.py
evalsig.py
models/OpenThai2.2-OCR-Text/        (ทั้งโฟลเดอร์ ~12.5 MB ยกเว้น .cache และ pytorch)
```

**ห้ามคัดลอก** `out/`, `answer_key/`, `*.csv`, `*.xlsx`, `*.pdf` (มีเลขบัตรประชาชน)

ตัวอย่างจากเครื่องผู้พัฒนา (Windows → Linux):

```powershell
cd "C:\TFAC-Project\TFAC-Developer-Frontend\PHP\CPD online\cpd_proto"
scp Dockerfile .dockerignore requirements-ocr.txt ocr_api.py ocr_sheet.py sigcheck.py evalsig.py user@10.10.27.99:/opt/cpd-ocr/
scp -r models user@10.10.27.99:/opt/cpd-ocr/
```

---

## 2. Build image

```bash
cd /opt/cpd-ocr
docker build -t cpd-ocr .
```

เครื่องต้องออก internet ได้ตอน build (โหลด python และ library จาก PyPI) หลัง build แล้วไม่ต้องใช้ internet

---

## 3. รัน OCR (ฟังเฉพาะในเครื่อง ให้ HTTPS เป็นทางเข้าเดียว)

**Linux**

```bash
docker run -d --name cpd-ocr --restart unless-stopped \
  --network host \
  -e OCR_HOST=127.0.0.1 \
  -e OCR_PORT=8765 \
  -e OCR_ALLOWED_ORIGINS=https://dev-eservice.tfac.or.th \
  cpd-ocr
```

**Windows (Docker Desktop)**

```powershell
docker run -d --name cpd-ocr --restart unless-stopped `
  -p 127.0.0.1:8765:8765 `
  -e OCR_ALLOWED_ORIGINS=https://dev-eservice.tfac.or.th `
  cpd-ocr
```

ค่าที่ตั้งได้ (ใน `ocr_api.py`):

| ตัวแปร | ความหมาย |
|---|---|
| `OCR_ALLOWED_ORIGINS` | เว็บที่เรียกได้ คั่นด้วย `,` (เพิ่ม production ทีหลัง เช่น `https://eservice.tfac.or.th`) |
| `OCR_ALLOWED_IPS` | IP ที่เรียกได้ (ถ้ามี HTTPS proxy ข้างหน้า IP ที่เห็นจะเป็น 127.0.0.1 จึงให้ใช้ firewall แทน) |
| `OCR_API_KEY` | **ไม่ต้องตั้ง** ในโหมดเบราว์เซอร์ (หน้าเว็บไม่ได้ส่ง key) |
| `OCR_HOST` / `OCR_PORT` | ที่อยู่ที่ฟัง ค่าเริ่ม 127.0.0.1:8765 |

ตรวจ:

```bash
curl http://127.0.0.1:8765/health        # ต้องได้ {"ok": true}
docker logs cpd-ocr
```

---

## 4. เปิด firewall

เปิดเฉพาะพอร์ต HTTPS (เช่น 8443) ให้วงเครือข่ายเจ้าหน้าที่ **ไม่เปิด 8765 ออกนอกเครื่อง**

Linux (ufw) ตัวอย่าง วงเครือข่าย `10.10.27.0/24` (ถาม IT ว่าวงจริงคืออะไร):

```bash
sudo ufw allow from 10.10.27.0/24 to any port 8443 proto tcp
```

Windows:

```powershell
New-NetFirewallRule -DisplayName "CPD OCR HTTPS" -Direction Inbound -Protocol TCP -LocalPort 8443 -RemoteAddress 10.10.27.0/24 -Action Allow
```

---

## 5. HTTPS ข้างหน้า OCR

ใช้ Caddy (ง่ายสุด) หรือ nginx ก็ได้ ต้องมีไฟล์ใบรับรองจากขั้นที่ 0

**Caddy** (`/etc/caddy/Caddyfile`):

```
ocr-dev.tfac.or.th:8443 {
    tls /etc/caddy/certs/ocr-dev.crt /etc/caddy/certs/ocr-dev.key
    request_body {
        max_size 50MB
    }
    reverse_proxy 127.0.0.1:8765 {
        transport http {
            response_header_timeout 15m
        }
    }
}
```

**nginx** (แทน Caddy):

```
server {
    listen 8443 ssl;
    server_name ocr-dev.tfac.or.th;
    ssl_certificate     /etc/nginx/certs/ocr-dev.crt;
    ssl_certificate_key /etc/nginx/certs/ocr-dev.key;
    client_max_body_size 50m;
    location / {
        proxy_pass http://127.0.0.1:8765;
        proxy_read_timeout 900s;
    }
}
```

ไม่ต้องตั้ง CORS ที่ proxy เพราะ `ocr_api.py` ตอบ CORS และ `Access-Control-Allow-Private-Network` เองแล้ว

ตรวจจากเครื่องเจ้าหน้าที่:

```powershell
curl.exe https://ocr-dev.tfac.or.th:8443/health
curl.exe -i -X OPTIONS https://ocr-dev.tfac.or.th:8443/ocr -H "Origin: https://dev-eservice.tfac.or.th" -H "Access-Control-Request-Method: POST" -H "Access-Control-Request-Headers: content-type" -H "Access-Control-Request-Private-Network: true"
```

คำสั่งที่ 2 ต้องได้ `Access-Control-Allow-Origin: https://dev-eservice.tfac.or.th` และ `Access-Control-Allow-Private-Network: true`

---

## 6. เปลี่ยนหน้าเว็บให้เรียกเครื่องนี้

แก้ `cpd_online/admin_OCR/ocr_config.php`:

```php
define('OCR_BROWSER_URL', 'https://ocr-dev.tfac.or.th:8443/ocr');
```

แล้ว FTP `ocr_config.php` ขึ้น `cpd_online_ocr/admin_OCR/`

---

## 7. ทดสอบในเบราว์เซอร์

1. เปิดหน้ารายชื่อหลักสูตร กด **ตรวจสอบ (OCR)** แล้วเลือก PDF
2. Chrome อาจถามสิทธิ์ "เข้าถึงอุปกรณ์ในเครือข่ายภายใน" ให้กด **อนุญาต**
3. ดู log ที่เครื่อง OCR: `docker logs -f cpd-ocr` ต้องเห็นบรรทัด `OCR <รหัสหลักสูตร> จาก ...: N แถว X วินาที`

ถ้าขึ้น "ติดต่อ OCR ไม่ได้":

| อาการ | สาเหตุที่พบบ่อย |
|---|---|
| ใน Console มีคำว่า Mixed Content | ยังเรียก `http://` อยู่ ดูขั้นที่ 5 และ 6 |
| `ERR_CERT_AUTHORITY_INVALID` | เครื่องเจ้าหน้าที่ไม่เชื่อถือใบรับรอง ให้ IT ติดตั้ง CA |
| CORS error | `OCR_ALLOWED_ORIGINS` ไม่ตรงกับเว็บ (ต้องไม่มี `/` ท้าย) |
| ไม่มี log ที่เครื่อง OCR เลย | firewall หรือ Chrome บล็อกเครือข่ายภายใน |
| log ขึ้น `ocr failed` | ดูรายละเอียดใน `docker logs cpd-ocr` |

---

## 8. อัปเดตเมื่อแก้โค้ด OCR

คัดลอกไฟล์ที่แก้ (ขั้นที่ 1) แล้ว:

```bash
cd /opt/cpd-ocr
docker build -t cpd-ocr .
docker rm -f cpd-ocr
# รันคำสั่งในขั้นที่ 3 อีกครั้ง
```

ย้อนกลับ: ก่อน build ให้ `docker tag cpd-ocr cpd-ocr:old` ถ้ารุ่นใหม่มีปัญหา ให้รันขั้นที่ 3 ด้วย `cpd-ocr:old`

---

## 9. ข้อจำกัด

- OCR ทำได้ทีละไฟล์ ถ้าเจ้าหน้าที่หลายคนกดพร้อมกันจะต่อคิว (ใบ 3 หน้าประมาณ 30 วินาทีบน CPU ของเครื่องพัฒนา เครื่องนี้อาจเร็วหรือช้ากว่า)
- ไฟล์ PDF ถูกเขียนลงโฟลเดอร์ชั่วคราวในคอนเทนเนอร์ระหว่าง OCR และลบทันทีหลังเสร็จ log มีแค่รหัสหลักสูตรและจำนวนแถว ไม่มีชื่อหรือเลขบัตร
- เครื่องนี้มี Ollama อยู่แล้ว ถ้าภายหลังจะลอง Typhoon หรือ dots.mocr ผ่าน Ollama ให้ดูก่อนว่าเครื่องมีการ์ดจอไหม (`nvidia-smi`)
