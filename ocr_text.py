"""อ่านข้อความทั้งหน้า + ตำแหน่งบรรทัด (หนังสือยืนยันรายชื่อ / หนังสือรับรอง ที่เป็นภาพสแกน)

ใช้กับหน้าตรวจ Online / E-learning เท่านั้น ไม่เกี่ยวกับการอ่านใบลงทะเบียน Classroom (ocr_sheet.process_pdf)
ocr_api.py เรียกเมื่อ body มี "mode": "text"
คืนค่า list ต่อหน้า: {"page": 1, "image": JPEG base64, "lines": [{"text", "x0", "y0", "x1", "y1", "conf"}]}
ตำแหน่ง x / y เป็นสัดส่วนของหน้า (0-1) ให้เบราว์เซอร์วาดกรอบไฮไลต์บนรูปได้ทุกขนาด
"""
import ocr_sheet
import sigcheck as sc

MAX_TEXT_PAGES = 80  # หนังสือยืนยัน + หนังสือรับรองรายคน (มากกว่านี้ใช้เวลานานเกินที่เว็บรอ)


def box_edges(box):
    """กรอบข้อความ (4 จุด หรือ [x0, y0, x1, y1]) -> x0, y0, x1, y1"""
    if len(box) == 4 and not hasattr(box[0], "__len__"):
        return box[0], box[1], box[2], box[3]
    xs = [p[0] for p in box]
    ys = [p[1] for p in box]
    return min(xs), min(ys), max(xs), max(ys)


def process_text(pdf_path, ocr):
    ocr_sheet.check_pdf(pdf_path)
    pages = read_text_pages(enumerate(sc.render(pdf_path), 1), ocr, MAX_TEXT_PAGES)
    if not pages:
        raise ocr_sheet.SheetError("ไฟล์ PDF ไม่มีหน้าให้อ่าน")
    return pages


def process_text_range(pdf_path, ocr, page_start, page_end, page_offset=0):
    """อ่านเฉพาะหน้า page_start..page_end (ส่งทีละช่วงหน้า ให้แต่ละคำขอเสร็จก่อนเว็บตัดการเชื่อมต่อ)
    คืน (หน้าในช่วงนี้, จำนวนหน้าทั้งไฟล์) ช่วงที่ไม่มีหน้าอ่านได้ไม่ถือว่าผิด
    page_offset: ไฟล์นี้เป็นส่วนที่เบราว์เซอร์ตัดมา เลขหน้าที่คืนเป็นเลขหน้าของไฟล์จริง"""
    total = ocr_sheet.check_pdf(pdf_path, ocr_sheet.MAX_PAGES_CHUNKED)
    pages = read_text_pages(ocr_sheet.render_range(pdf_path, page_start, page_end, page_offset), ocr, None)
    return pages, total


def read_text_pages(pages_iter, ocr, max_pages):
    pages = []
    for pno, gray in pages_iter:
        if max_pages is not None and pno > max_pages:
            break
        if gray.size == 0:
            continue
        height, width = gray.shape[:2]
        result = ocr.read(gray)
        lines = []
        for ln in result["lines"]:
            text = ocr_sheet.thai_to_arabic(ln["text"].strip())
            if not text:
                continue
            x0, y0, x1, y1 = box_edges(ln["box"])
            lines.append({
                "text": text,
                "x0": round(x0 / width, 4),
                "y0": round(y0 / height, 4),
                "x1": round(x1 / width, 4),
                "y1": round(y1 / height, 4),
                "conf": round(float(ln["confidence"]), 3),
            })
        lines.sort(key=lambda one: (one["y0"], one["x0"]))
        pages.append({"page": pno, "image": ocr_sheet.page_image(gray), "lines": lines})
    return pages
