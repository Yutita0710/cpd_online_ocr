-- =====================================================================
-- ดึงข้อมูลตาราง "ยื่นชั่วโมง CPD : หน่วยงานฝึกอบรม (ผู้ทำบัญชี)"
-- หน้า admin/cpd_submit_acc_pending.php  (DB: cpd_online_new)
-- อ้างอิง query เดิมใน admin/cpd_submit_acc_search_pending.php
--   - หัวตาราง: course JOIN institution WHERE course.Status = 1 AND course.Code = ?
--   - รายคน   : attended_hours_acc_pending WHERE Course_ID = ? AND Status IN (1,2,4)
-- SELECT อย่างเดียว ไม่แก้ข้อมูล
-- วิธีใช้: เปลี่ยนรหัสหลักสูตรบรรทัด SET แล้วรันทีละ query
--          export ผลเป็น CSV/Excel แล้ววางลงชีตใน CPD_OCR_compare_template.xlsx
-- =====================================================================

SET @course_code = '69-06-001-1155-01';

-- ---------------------------------------------------------------------
-- Q1 ข้อมูลหลักสูตร -> วางในชีต "1_หลักสูตร_ระบบ"
-- ชั่วโมงในตาราง course เก็บเป็น "นาที" (หน้าเว็บหารด้วย 60)
-- ---------------------------------------------------------------------
SELECT
    i.Code                               AS institution_code,
    i.Name_TH                            AS institution_name,
    c.Code                               AS course_code,
    c.Name                               AS course_name,
    c.Approved_Date                      AS approved_date,
    c.Schedule                           AS schedule,
    c.Schedule_Time                      AS schedule_time,
    c.Course_Last_Date                   AS course_last_date,
    c.Location                           AS location,
    TRIM(CONCAT_WS(' ', c.Title_Name_Speaker, c.First_Name_Speaker, c.Last_Name_Speaker)) AS speaker,
    c.Speaker_ALL                        AS speaker_all,
    ct.Name                              AS course_type,
    c.Time_Attended_ACC_Subj1            AS approved_acc_min,
    c.Time_Attended_ACC_Ethics_Subj      AS approved_ethics_min,
    c.Time_Attended_ACC_Subj2            AS approved_other_min
FROM course c
INNER JOIN institution i ON c.Institution_ID = i.ID
LEFT JOIN course_type ct ON c.CPD_Type = ct.ID
WHERE c.Status = 1
  AND c.Code = @course_code;

-- ---------------------------------------------------------------------
-- Q2 รายชื่อที่หน่วยงานนำส่ง -> วางในชีต "2_รายชื่อ_ระบบ"
-- Status: 4 = รอตรวจ, 1 = ไม่ผ่านการตรวจสอบ, 2 = รอนำเข้าระบบ
-- ชั่วโมงเป็นนาที: Subj1 = การบัญชี, Ethics = จรรยาบรรณ, Subj2 = อื่นๆ
-- MySQL 5.x ไม่มี ROW_NUMBER() จึงใช้ตัวแปรนับลำดับ (เรียงตาม ID เหมือนหน้าเว็บ)
-- ---------------------------------------------------------------------
SET @seq = 0;
SELECT
    (@seq := @seq + 1)                   AS seq,
    t.*
FROM (
    SELECT
        p.ID                             AS pending_id,
        p.ID_No                          AS id_no,
        p.First_Name_TH                  AS first_name,
        p.Middle_Name_TH                 AS middle_name,
        p.Last_Name_TH                   AS last_name,
        p.Time_Attended_ACC_Subj1        AS acc_min,
        p.Time_Attended_ACC_Ethics_Subj  AS ethics_min,
        p.Time_Attended_ACC_Subj2        AS other_min,
        p.Status                         AS status,
        (SELECT GROUP_CONCAT(pr.Name SEPARATOR ', ')
           FROM attended_hours_acc_pending_remark r
           INNER JOIN attended_hours_pending_remark_status pr ON pr.ID = r.Pending_Remark_ID
          WHERE r.Attended_Hours_Acc_Pending_ID = p.ID
            AND r.Active = 1)            AS pending_remark,
        p.Extra_Pending_Remark           AS extra_remark
    FROM attended_hours_acc_pending p
    INNER JOIN course c ON c.ID = p.Course_ID
    WHERE c.Status = 1
      AND c.Code = @course_code
      AND p.Status IN (1, 2, 4)
    ORDER BY p.ID ASC
) t;
