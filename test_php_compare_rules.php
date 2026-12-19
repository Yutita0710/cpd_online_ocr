<?php
// ทดสอบตรรกะเทียบวันที่และรายชื่อใน ocr_compare_lib.php (รันด้วย php cpd_proto/test_php_compare_rules.php)
error_reporting(E_ALL);
ini_set('display_errors', '1');

if (!defined('OCR_MIN_SIGNATURE_SCORE')) {
    define('OCR_MIN_SIGNATURE_SCORE', 0.5);
}
if (!defined('OCR_MIN_CONFIDENCE')) {
    define('OCR_MIN_CONFIDENCE', 0.9);
}
if (!defined('OCR_REMARK_NO_EVIDENCE')) {
    define('OCR_REMARK_NO_EVIDENCE', 11);
}
if (!defined('OCR_REMARK_SIGNATURE_DIFF')) {
    define('OCR_REMARK_SIGNATURE_DIFF', 18);
}
if (!defined('OCR_REMARK_CONFIRM_ATTEND')) {
    define('OCR_REMARK_CONFIRM_ATTEND', 19);
}
if (!defined('OCR_REMARK_CONFIRM_DEDUCT')) {
    define('OCR_REMARK_CONFIRM_DEDUCT', 20);
}
if (!defined('OCR_REMARK_PASS')) {
    define('OCR_REMARK_PASS', 24);
}
if (!defined('OCR_DEV_FAKE_SURNAME')) {
    define('OCR_DEV_FAKE_SURNAME', '');
}
if (!defined('OCR_REMARK_PREFIX')) {
    define('OCR_REMARK_PREFIX', 'OCR:');
}

require_once __DIR__ . '/../cpd_online/admin_OCR/ocr_compare_lib.php';

$pass = 0;
$fail = 0;

function check_eq($name, $actual, $expected)
{
    global $pass, $fail;
    if ($actual === $expected) {
        $pass++;
        echo "[PASS] $name\n";
    } else {
        $fail++;
        echo "[FAIL] $name\n  expected: " . json_encode($expected, JSON_UNESCAPED_UNICODE) . "\n  actual:   " . json_encode($actual, JSON_UNESCAPED_UNICODE) . "\n";
    }
}

// 1. ทดสอบแก้เลขวันที่จากชื่อวันในสัปดาห์
check_eq(
    'weekday fix: ฯ1 ธันวาคม 2569 (ศุกร์) -> 11',
    ocr_dates_in_text(ocr_fix_weekday_dates('วันศุกร์ ที่ ฯ1 ธันวาคม 2569 โดยวิทยากร "อาจารย์ธนเดช มหโภไคย"')),
    array('2026-12-11')
);
check_eq(
    'weekday fix: 1ฯ ธันวาดม 2569 (ศุกร์) -> 11',
    ocr_dates_in_text(ocr_fix_weekday_dates('วันศุกร์ ที่ 1ฯ ธันวาดม 2569')),
    array('2026-12-11')
);
check_eq(
    'weekday fix: 1 ธันวาคม 2569 (พุธ) -> 9 (เคสเดิม)',
    ocr_dates_in_text(ocr_fix_weekday_dates('วันพุธ ที่ 1 ธันวาคม 2569')),
    array('2026-12-09')
);
check_eq(
    'weekday fix: 11 ตกเหลือ 1 ในวันศุกร์ -> 4 หรือ 11? (4 และ 11: lookalike 1->4 ตรงศุกร์จึงได้ 4 หรือถ้าแก้ไม่ได้ต้องไม่มั่ว)',
    in_array(ocr_dates_in_text(ocr_fix_weekday_dates('วันศุกร์ ที่ 11 ธันวาคม 2569'))[0], array('2026-12-11'), true),
    true
);

// 2. ทดสอบ course_check วันที่: เคส 541-03 เมื่อส่งเฉพาะบรรทัดที่เพี้ยนเป็น ฯ1
$course541 = array(
    'institution_code' => '06-001',
    'institution_name' => 'บริษัท ฝึกอบรมและสัมมนาธรรมนิติ จำกัด',
    'course_code' => '69-06-001-541-03',
    'course_name' => 'การวิเคราะห์และบริหารความเสี่ยงอัตราแลกเปลี่ยนเงินตราต่างประเทศ',
    'approved_date' => '',
    'course_first_date' => '2026-12-11',
    'course_last_date' => '2026-12-11',
    'location' => 'โรงแรมอินเตอร์คอนติเนนตัล กรุงเทพ',
    'speaker' => 'นายธนเดช มหโภไคย',
    'speaker_all' => '',
    'approved_acc_min' => 360,
    'approved_ethics_min' => 0,
    'approved_other_min' => 0,
);
$chkFixed = ocr_check_course($course541, array(
    'บริษัท ฝึกอบรมและสัมมนาธรรมนิติ จำกัด',
    'หลักสูตร “การวิเคราะห์และบริหารความเสี่ยงอัตราแลกเปลี่ยนเงินตราต่างประเทศ”',
    'วันศุกร์ ที่ ฯ1 ธันวาคม 2569 โดยวิทยากร “อาจารย์ธนเดช มหโภไคย " เวลา "o9.00-16.30 น.”',
));
check_eq('course_check 541-03 schedule (only garbled ฯ1 line) -> match', $chkFixed['schedule']['status'], 'match');
check_eq('course_check 541-03 speaker -> match', $chkFixed['speaker']['status'], 'match');

// วันที่ผิดจริง (วันอังคาร 22 ธ.ค. 2569 ตรงวันอังคาร ไม่ได้เพี้ยน) ต้องยังขึ้นแดง mismatch!
$chkWrong = ocr_check_course($course541, array(
    'วันอังคาร ที่ 22 ธันวาคม 2569',
));
check_eq('course_check genuine wrong date -> mismatch (red)', $chkWrong['schedule']['status'], 'mismatch');

// วันที่ขัดกับชื่อวันในสัปดาห์และแก้ไม่ได้แบบเดียว (เช่น วันศุกร์ ที่ 2 ธันวาคม 2569: lookalike 2->7=จันทร์) -> near (yellow)
$chkConflict = ocr_check_course($course541, array(
    'วันศุกร์ ที่ 2 ธันวาคม 2569',
));
check_eq('course_check weekday conflict same month -> near (yellow)', $chkConflict['schedule']['status'], 'near');

// เคส 846-01: ระบบมีหลายวัน/หลายรอบ (15/12/2569 - 15/09/2569) แต่เอกสารไฟล์นี้มีวันเดียวที่ตรงกัน (15/12/2569) -> match (green)
$chkPartial = ocr_check_dates(array('2026-12-15', '2026-09-15'), array('2026-12-15'));
check_eq('ocr_check_dates partial match (15/12 in [15/12, 15/09]) -> match (green)', $chkPartial['status'], 'match');

// 3. ทดสอบตัดคำนำหน้าแบบยืดหยุ่น + สระลอย
check_eq('clean prefix นส.', ocr_clean_first_name('นส.ธนพร'), 'ธนพร');
check_eq('clean prefix น.ส', ocr_clean_first_name('น.สธนพร'), 'ธนพร');
check_eq('clean prefix ดร.', ocr_clean_first_name('ดร.ประภาศรี'), 'ประภาศรี');
check_eq('thai base strips vowels/tones', ocr_thai_base('ปัณณ์มณี'), 'ปณณมณ');

// 4. ทดสอบ fuzzy matching: สระลอยหายหลายจุด + เลขบัตรอ่านสั้น (0310031)
$people = array(
    array(
        'seq' => 1, 'pending_id' => 101,
        'id_no' => '3100310012345', 'id_clean' => '3100310012345',
        'first_name' => 'ปัณณ์มณี', 'middle_name' => '', 'last_name' => 'หมื่นสุนทร',
        'first_clean' => 'ปัณณ์มณี', 'middle_clean' => '', 'last_clean' => 'หมื่นสุนทร',
        'name_key' => 'ปัณณ์มณี|หมื่นสุนทร',
        'acc_min' => 360, 'ethics_min' => 0, 'other_min' => 0, 'total_min' => 360, 'status' => 4,
    ),
    array(
        'seq' => 2, 'pending_id' => 102,
        'id_no' => '1100501559938', 'id_clean' => '1100501559938',
        'first_name' => 'สมชาย', 'middle_name' => 'กลาง', 'last_name' => 'ใจดี',
        'first_clean' => 'สมชาย', 'middle_clean' => 'กลาง', 'last_clean' => 'ใจดี',
        'name_key' => 'สมชาย|ใจดี',
        'acc_min' => 360, 'ethics_min' => 0, 'other_min' => 0, 'total_min' => 360, 'status' => 4,
    ),
);
$ocrRows = ocr_normalize_rows(array(
    // สระ/วรรณยุกต์หาย 4 ตัว (ั, ์, ี, ื, ่ -> ปณณมณ หมนสุนทร) + เลขบัตรอ่านไม่ครบ
    array(
        'ลำดับบนใบ' => '1', 'หน้า' => '1', 'เลขบัตร (OCR)' => '310031', 'เลขบัตร (ดิบ)' => '310031',
        'ชื่อ (OCR)' => 'นส.ปณณมณ', 'สกุล (OCR)' => 'หมนสุนทร',
        'ลายเซ็นเช้า (OCR)' => 'มี', 'ลายเซ็นบ่าย (OCR)' => 'มี', 'ความมั่นใจ OCR (0-1)' => '0.82',
    ),
    // คนที่มี middle_name
    array(
        'ลำดับบนใบ' => '2', 'หน้า' => '1', 'เลขบัตร (OCR)' => '', 'เลขบัตร (ดิบ)' => '',
        'ชื่อ (OCR)' => 'นายสมชาย กลาง', 'สกุล (OCR)' => 'ใจดี',
        'ลายเซ็นเช้า (OCR)' => 'มี', 'ลายเซ็นบ่าย (OCR)' => 'มี', 'ความมั่นใจ OCR (0-1)' => '0.96',
    ),
));
$cmp = ocr_compare($course541, $people, $ocrRows);
check_eq('fuzzy vowel-drop + partial ID matched person 101', $cmp['rows'][0]['person']['pending_id'], 101);
check_eq('fuzzy match is yellow (not auto-green)', $cmp['rows'][0]['verdict'], 'เหลือง');
check_eq('middle_name exact match person 102', $cmp['rows'][1]['person']['pending_id'], 102);
check_eq('missing count is 0', count($cmp['missing']), 0);

// 5. ทดสอบ OCR_DEV_FAKE_SURNAME ใน ocr_fuzzy_person โดยตรง
$devPeople = array(
    array(
        'seq' => 1, 'pending_id' => 201,
        'id_no' => '3100902394804', 'id_clean' => '3100902394804',
        'first_name' => 'ประภาศรี', 'middle_name' => '', 'last_name' => 'รักบัญชี',
        'first_clean' => 'ประภาศรี', 'middle_clean' => '', 'last_clean' => 'รักบัญชี',
        'name_key' => 'ประภาศรี|รักบัญชี',
    ),
);
$devRow = array(
    'id' => '',
    'ocr' => array('เลขบัตร (ดิบ)' => ''),
    'readings' => array(array('คุณประภาศร', 'สมในทรัพย์')), // ชื่อต้นตก ี 1 ตัว + นามสกุลจริงไม่ใช่ รักบัญชี
);
$devFuzzy = ocr_fuzzy_person($devRow, $devPeople, array(), 'รักบัญชี');
check_eq('dev fake surname fuzzy match finds person 201', $devFuzzy !== null ? $devFuzzy[0] : null, 0);

echo "\nSummary: $pass passed, $fail failed\n";
exit($fail > 0 ? 1 : 0);
