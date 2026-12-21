# OCR API ใบลงทะเบียน CPD (OpenThai2.2-OCR-Text บน CPU ไม่ต่อ internet ตอนรัน)
#
# build:  docker build -t cpd-ocr .
# run:    docker run -d --name cpd-ocr -p 127.0.0.1:8765:8765 ^
#           -e OCR_ALLOWED_ORIGINS=https://dev-eservice.tfac.or.th,https://eservice.tfac.or.th cpd-ocr
#         (-p 127.0.0.1:... = เปิดให้เครื่องนี้เท่านั้น เครื่องอื่นในเครือข่ายเรียกไม่ได้)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONIOENCODING=utf-8 \
    OCR_HOST=0.0.0.0 \
    OCR_PORT=8765

WORKDIR /app

COPY requirements-ocr.txt .
RUN pip install --no-cache-dir -r requirements-ocr.txt

# สคริปต์และโมเดล (โมเดลอยู่ใน image แล้ว ไม่ต้องดาวน์โหลดตอนรัน)
COPY ocr_api.py ocr_sheet.py ocr_text.py sigcheck.py evalsig.py ./
COPY models/OpenThai2.2-OCR-Text/ ./models/OpenThai2.2-OCR-Text/

# ไม่รันด้วย root
RUN useradd --create-home --uid 10001 ocr
USER ocr

EXPOSE 8765
CMD ["python", "ocr_api.py"]
