"""ทดสอบ OCR กับไฟล์ PDF ทั้งหมดในโฟลเดอร์ รูปแบบ Classroom และสรุปผลเป็น JSON + ตาราง Markdown

ใช้:
  python cpd_proto/test_classroom_pdfs.py [--out cpd_proto/out/classroom_audit.json]
"""
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DEFAULT_DIR = ROOT / "เงื่อนไขตามตรวจรายชื่อ(11-12-69)" / "หลักฐานการลงทะเบียนทั้ง 3 รูปแบบ" / "รูปแบบ Classroom"

sys.path.insert(0, str(HERE))
import ocr_sheet as osht  # noqa: E402


def parse_dates_via_php(header_lines, php_exe):
    """เรียกใช้ ocr_fix_weekday_dates + ocr_dates_in_text ของ PHP จริง เพื่อดูวันที่ที่เว็บจะเห็น"""
    if not php_exe or not header_lines:
        return []
    php_lib = str((ROOT / "cpd_online" / "admin_OCR" / "ocr_compare_lib.php").resolve()).replace("\\", "/")
    code = (
        f"define('OCR_DEV_FAKE_SURNAME', '');"
        f"require '{php_lib}';"
        f"$lines = json_decode(stream_get_contents(STDIN), true);"
        f"$dates = array();"
        f"foreach ($lines as $l) {{"
        f"  $fixed = ocr_fix_weekday_dates($l);"
        f"  $dates = array_merge($dates, ocr_dates_in_text($fixed));"
        f"}}"
        f"echo json_encode(array_values(array_unique($dates)), JSON_UNESCAPED_UNICODE);"
    )
    try:
        p = subprocess.run(
            [php_exe, "-r", code],
            input=json.dumps(header_lines, ensure_ascii=False).encode("utf-8"),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=15,
            check=False,
        )
        if p.returncode == 0 and p.stdout:
            return json.loads(p.stdout.decode("utf-8"))
    except Exception:
        pass
    return []


def find_php():
    for cand in ("php", r"C:\Users\yutita.ka\.config\herd-lite\bin\php.exe"):
        try:
            r = subprocess.run([cand, "-v"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=5, check=False)
            if r.returncode == 0:
                return cand
        except Exception:
            pass
    return None


def audit_pdf(pdf_path, ocr, php_exe):
    rel = str(pdf_path.relative_to(DEFAULT_DIR)) if DEFAULT_DIR in pdf_path.parents else pdf_path.name
    header = []
    t0 = time.perf_counter()
    try:
        doc = osht.sc.pymupdf.open(str(pdf_path))
        page_count = doc.page_count
        doc.close()
    except Exception:
        page_count = 0

    try:
        rows = osht.process_pdf(str(pdf_path), ocr=ocr, header_out=header)
        elapsed = round(time.perf_counter() - t0, 2)
    except Exception as exc:
        return {
            "file": rel,
            "pages": page_count,
            "seconds": round(time.perf_counter() - t0, 2),
            "error": f"{type(exc).__name__}: {exc}",
        }

    total = len(rows)
    valid_id = sum(1 for r in rows if osht.checksum_ok_safe(r["เลขบัตร (OCR)"]))
    cpa_only = sum(1 for r in rows if not osht.checksum_ok_safe(r["เลขบัตร (OCR)"]) and r.get("เลข CPA (OCR)"))
    empty_name = sum(1 for r in rows if not r["ชื่อ (OCR)"].strip())
    empty_last = sum(1 for r in rows if r["ชื่อ (OCR)"].strip() and not r["สกุล (OCR)"].strip())
    low_conf = sum(
        1 for r in rows
        if r["ความมั่นใจ OCR (0-1)"] != "" and float(r["ความมั่นใจ OCR (0-1)"]) < 0.9
    )
    sig_unsure = sum(
        1 for r in rows
        if r["ลายเซ็นเช้า (OCR)"] == "ไม่แน่ใจ" or r["ลายเซ็นบ่าย (OCR)"] == "ไม่แน่ใจ"
    )
    sig_missing = sum(
        1 for r in rows
        if r["ลายเซ็นเช้า (OCR)"] == "ไม่มี" or r["ลายเซ็นบ่าย (OCR)"] == "ไม่มี"
    )
    merge_suspect = sum(1 for r in rows if "อาจรวม" in r.get("หมายเหตุ", ""))
    parsed_dates = parse_dates_via_php(header[:300], php_exe)
    sample_issues = []
    for r in rows:
        problems = []
        if not r["ชื่อ (OCR)"].strip():
            problems.append("no_name")
        if r["เลขบัตร (OCR)"] and not osht.checksum_ok_safe(r["เลขบัตร (OCR)"]):
            problems.append(f"bad_id={r['เลขบัตร (OCR)']}")
        elif not r["เลขบัตร (OCR)"] and not r.get("เลข CPA (OCR)"):
            problems.append("empty_id")
        if problems and len(sample_issues) < 5:
            sample_issues.append(
                f"p{r['หน้า']}#{r['ลำดับบนใบ']} ({r['ชื่อ (OCR)']} {r['สกุล (OCR)']}): {','.join(problems)}"
            )

    return {
        "file": rel,
        "pages": page_count,
        "seconds": elapsed,
        "rows": total,
        "valid_id": valid_id,
        "cpa_only": cpa_only,
        "empty_name": empty_name,
        "empty_last": empty_last,
        "low_conf": low_conf,
        "sig_unsure": sig_unsure,
        "sig_missing": sig_missing,
        "merge_suspect": merge_suspect,
        "dates": parsed_dates,
        "header_count": len(header),
        "sample_issues": sample_issues,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dir", default=str(DEFAULT_DIR))
    parser.add_argument("--out", default=str(HERE / "out" / "classroom_audit.json"))
    args = parser.parse_args()

    pdfs = sorted(Path(args.dir).rglob("*.pdf"))
    php_exe = find_php()
    print(f"Found {len(pdfs)} PDFs (PHP helper: {php_exe or 'none'})", flush=True)
    ocr = osht.load_ocr()

    results = []
    for idx, pdf in enumerate(pdfs, 1):
        print(f"[{idx}/{len(pdfs)}] {pdf.name} ...", flush=True)
        res = audit_pdf(pdf, ocr, php_exe)
        results.append(res)
        if "error" in res:
            print(f"  ERROR: {res['error']} ({res['seconds']}s)", flush=True)
        else:
            print(
                f"  rows={res['rows']}, id_ok={res['valid_id']}/{res['rows']}, "
                f"no_name={res['empty_name']}, low_conf={res['low_conf']}, "
                f"dates={res['dates']} ({res['seconds']}s)",
                flush=True,
            )

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    md_path = os.path.splitext(args.out)[0] + ".md"
    lines = [
        "# ผลทดสอบ OCR ไฟล์ PDF ทั้งหมดใน รูปแบบ Classroom\n",
        "| # | ไฟล์ | หน้า | แถว | เลขบัตรถูก | ชื่อว่าง | มั่นใจ<90% | ลายเซ็นไม่แน่ใจ | วันที่ที่อ่านได้ | เวลา (วิ) |",
        "|---|---|---:|---:|---:|---:|---:|---:|---|---:|",
    ]
    for i, r in enumerate(results, 1):
        if "error" in r:
            lines.append(f"| {i} | `{r['file']}` | {r['pages']} | ERROR | - | - | - | - | {r['error']} | {r['seconds']} |")
        else:
            dates = ", ".join(r["dates"]) if r["dates"] else "-"
            lines.append(
                f"| {i} | `{r['file']}` | {r['pages']} | {r['rows']} | {r['valid_id']}/{r['rows']} | "
                f"{r['empty_name']} | {r['low_conf']} | {r['sig_unsure']} | {dates} | {r['seconds']} |"
            )
    with open(md_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(f"\nSaved JSON report -> {args.out}", flush=True)
    print(f"Saved Markdown report -> {md_path}", flush=True)


if __name__ == "__main__":
    main()
