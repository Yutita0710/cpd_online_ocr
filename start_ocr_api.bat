@echo off
chcp 65001 > nul
rem เปิด OCR API ให้ PHP บน server dev เรียกมาที่เครื่องนี้ (ทางที่ 2)
rem แก้ 3 ค่าด้านล่างก่อนใช้ แล้วดับเบิลคลิกไฟล์นี้ ปิดหน้าต่าง = ปิด API

rem รหัสลับ ต้องตรงกับ OCR_API_KEY ใน admin_OCR\ocr_config.php (สร้างด้วย: python -c "import secrets; print(secrets.token_hex(24))")
rem ค่า CHANGE_ME สั้นกว่า 16 ตัว โปรแกรมจะไม่ยอมเปิดจนกว่าจะเปลี่ยน
set OCR_API_KEY=CHANGE_ME

rem IP ของเครื่องนี้ในวง LAN (ดูจาก ipconfig) ห้ามใช้ 0.0.0.0
set OCR_HOST=192.168.0.xxx

rem IP ของ web server ที่ยอมให้เรียก (ถ้าไม่รู้ ให้ใส่ไว้ก่อน แล้วดู log บรรทัด "ปฏิเสธ IP ..." จะเห็น IP จริง)
set OCR_ALLOWED_IPS=192.168.0.yyy

set OCR_PORT=8765
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"
"C:\Users\yutita.ka\AppData\Local\Programs\Python\Python312\python.exe" ocr_api.py
pause
