-- =====================================================================
-- เหมือน query_pending_acc.sql แต่ดึงหลายหลักสูตรในครั้งเดียว
-- ผลมีคอลัมน์ course_code นำหน้า เพื่อแยกเป็นรายหลักสูตรภายหลัง
-- SELECT อย่างเดียว ไม่แก้ข้อมูล
-- วางผล Q1 ในชีต Q1 และผล Q2 ในชีต Q2 ของไฟล์ ระบบ_หลายหลักสูตร.xlsx
-- =====================================================================

-- Q1 ข้อมูลหลักสูตร (ชั่วโมงเป็นนาที)
SELECT
    c.Code                               AS course_code,
    i.Code                               AS institution_code,
    i.Name_TH                            AS institution_name,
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
  AND c.Code IN ('69-01-001-333-01', '69-06-001-316-01', '69-06-004-001-01', '69-06-227-001-01')
ORDER BY c.Code;

-- Q2 รายชื่อที่หน่วยงานนำส่ง (Status 4 = รอตรวจ, 1 = ไม่ผ่าน, 2 = รอนำเข้า)
SELECT
    c.Code                               AS course_code,
    p.ID                                 AS pending_id,
    p.ID_No                              AS id_no,
    p.First_Name_TH                      AS first_name,
    p.Middle_Name_TH                     AS middle_name,
    p.Last_Name_TH                       AS last_name,
    p.Time_Attended_ACC_Subj1            AS acc_min,
    p.Time_Attended_ACC_Ethics_Subj      AS ethics_min,
    p.Time_Attended_ACC_Subj2            AS other_min,
    p.Status                             AS status,
    (SELECT GROUP_CONCAT(pr.Name SEPARATOR ', ')
       FROM attended_hours_acc_pending_remark r
       INNER JOIN attended_hours_pending_remark_status pr ON pr.ID = r.Pending_Remark_ID
      WHERE r.Attended_Hours_Acc_Pending_ID = p.ID
        AND r.Active = 1)                AS pending_remark,
    p.Extra_Pending_Remark               AS extra_remark
FROM attended_hours_acc_pending p
INNER JOIN course c ON c.ID = p.Course_ID
WHERE c.Status = 1
  AND c.Code IN ('69-01-001-333-01', '69-06-001-316-01', '69-06-004-001-01', '69-06-227-001-01')
  AND p.Status IN (1, 2, 4)
ORDER BY c.Code, p.ID;
