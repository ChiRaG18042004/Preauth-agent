# Evaluation results

Run on 14 synthetic cases, LLM provider: `offline`.

| Metric | Value |
|---|---|
| Decision accuracy | 100% |
| Mean citation recall (expected rule ids cited) | 100% |
| Guardrail pass rate | 100% |
| Mean latency | 8.6 ms |

| Case | Scenario | Expected | Actual | Citations | Guardrails |
|---|---|---|---|---|---|
| TC01 | MRI lumbar spine after 8 weeks of conservative care | APPROVE | ✅ APPROVE | GEN-001, GEN-002, GEN-004, GEN-005, IMG-LS-01, IMG-LS-02 | pass |
| TC02 | MRI lumbar spine too early, red flags explicitly negated | DENY | ✅ DENY | GEN-006, IMG-LS-02 | pass |
| TC03 | MRI lumbar spine with cauda equina red flag (waiver) | APPROVE | ✅ APPROVE | GEN-001, GEN-002, GEN-004, GEN-005, IMG-LS-01, IMG-LS-02 | pass |
| TC04 | MRI knee without the required prior X-ray | REQUEST_INFO | ✅ REQUEST_INFO | GEN-004, GEN-006, IMG-KN-02 | pass |
| TC05 | Total knee arthroplasty meeting all criteria | APPROVE | ✅ APPROVE | GEN-001, GEN-002, GEN-004, GEN-005, ORT-TKA-01, ORT-TKA-02, ORT-TKA-03, ORT-TKA-04, ORT-TKA-05 | pass |
| TC06 | Total knee arthroplasty with BMI above limit | DENY | ✅ DENY | GEN-006, ORT-TKA-04 | pass |
| TC07 | Bariatric surgery under Silver HMO (plan exclusion) | DENY | ✅ DENY | GEN-005, GEN-006 | pass |
| TC08 | Bariatric surgery missing psychological evaluation | REQUEST_INFO | ✅ REQUEST_INFO | BAR-04, GEN-004, GEN-006 | pass |
| TC09 | Cosmetic rhinoplasty | DENY | ✅ DENY | GEN-006, PLS-RH-01 | pass |
| TC10 | Adalimumab after methotrexate failure | APPROVE | ✅ APPROVE | GEN-001, GEN-002, GEN-004, GEN-005, RX-ADA-01, RX-ADA-02, RX-ADA-03 | pass |
| TC11 | Colonoscopy (not on preauthorization list) | APPROVE | ✅ APPROVE | GEN-001, GEN-002, GEN-003, GEN-005 | pass |
| TC12 | Coverage lapsed before date of service | DENY | ✅ DENY | GEN-001, GEN-006 | pass |
| TC13 | In-lab sleep study, out-of-network on HMO | DENY | ✅ DENY | GEN-002, GEN-006, SLP-02 | pass |
| TC14 | Ambiguous procedure description, no code | REQUEST_INFO | ✅ REQUEST_INFO | GEN-004 | pass |

## Answers

**TC01**: Approved: preauthorization for CPT 72148 (MRI lumbar spine without contrast) for member M1001, date of service 2026-12-20 is approved; all 6 applicable criteria are met. Clinical criteria: Diagnosis M54.50 is a covered indication [IMG-LS-01]; 8 weeks of conservative therapy documented (minimum 6) [IMG-LS-02]. Eligibility, network, benefit and documentation checks passed [GEN-001] [GEN-002] [GEN-005] [GEN-004].

**TC02**: Denied: preauthorization for CPT 72148 (MRI lumbar spine without contrast) for member M1007, date of service 2026-12-20 is denied. Reason: Only 2 weeks of conservative therapy documented (minimum 6) and no red flag [IMG-LS-02]. The member or provider may appeal within 180 days [GEN-006].

**TC03**: Approved: preauthorization for CPT 72148 (MRI lumbar spine without contrast) for member M1001, date of service 2026-12-20 is approved; all 6 applicable criteria are met. Clinical criteria: Diagnosis M54.16 is a covered indication [IMG-LS-01]; Conservative-therapy requirement waived: red flag (cauda equina) [IMG-LS-02]. Eligibility, network, benefit and documentation checks passed [GEN-001] [GEN-002] [GEN-005] [GEN-004].

**TC04**: Additional information is required before a decision on CPT 73721 (MRI knee (lower extremity joint) without contrast) for member M1004, date of service 2026-12-20: Missing document(s): xray_report [IMG-KN-02]. Please resubmit with the missing information within 14 calendar days [GEN-004]. This is not a denial [GEN-006].

**TC05**: Approved: preauthorization for CPT 27447 (Total knee arthroplasty) for member M1002, date of service 2026-12-20 is approved; all 9 applicable criteria are met. Clinical criteria: Diagnosis M17.11 is a covered indication [ORT-TKA-01]; Kellgren-Lawrence grade = 4 (minimum 3) [ORT-TKA-02]; 24 weeks of conservative therapy documented (minimum 12) [ORT-TKA-03]; BMI = 31.4 (must be below 40) [ORT-TKA-04]; Required document(s) present: imaging_report, operative_plan [ORT-TKA-05]. Eligibility, network, benefit and documentation checks passed [GEN-001] [GEN-002] [GEN-005] [GEN-004].

**TC06**: Denied: preauthorization for CPT 27447 (Total knee arthroplasty) for member M1007, date of service 2026-12-20 is denied. Reason: BMI = 42.3, exceeds the limit (must be below 40) [ORT-TKA-04]. The member or provider may appeal within 180 days [GEN-006].

**TC07**: Denied: preauthorization for CPT 43644 (Laparoscopic gastric bypass (bariatric surgery)) for member M1003, date of service 2026-12-20 is denied. Reason: CPT 43644 is excluded under Silver HMO [GEN-005]. The member or provider may appeal within 180 days [GEN-006].

**TC08**: Additional information is required before a decision on CPT 43644 (Laparoscopic gastric bypass (bariatric surgery)) for member M1004, date of service 2026-12-20: Missing document(s): psych_evaluation [BAR-04]. Please resubmit with the missing information within 14 calendar days [GEN-004]. This is not a denial [GEN-006].

**TC09**: Denied: preauthorization for CPT 30400 (Rhinoplasty, primary) for member M1005, date of service 2026-12-20 is denied. Reason: Submitted diagnosis Z41.1 is not a covered indication (covered: J34.2, J34.89, M95.0, S02.2) [PLS-RH-01]. The member or provider may appeal within 180 days [GEN-006].

**TC10**: Approved: preauthorization for CPT J0135 (Adalimumab injection (specialty biologic)) for member M1001, date of service 2026-12-20 is approved; all 7 applicable criteria are met. Clinical criteria: Diagnosis M05.79 is a covered indication [RX-ADA-01]; 5 months of methotrexate with inadequate response [RX-ADA-02]; Required document(s) present: tb_screening [RX-ADA-03]. Eligibility, network, benefit and documentation checks passed [GEN-001] [GEN-002] [GEN-005] [GEN-004].

**TC11**: Approved: no preauthorization is required for CPT 45378 (Diagnostic colonoscopy) for member M1008, date of service 2026-12-20 [GEN-003]; it is approved administratively because coverage is active [GEN-001].

**TC12**: Denied: preauthorization for CPT 72148 (MRI lumbar spine without contrast) for member M1006, date of service 2026-12-20 is denied. Reason: Coverage is not active on the date of service [GEN-001]. The member or provider may appeal within 180 days [GEN-006].

**TC13**: Denied: preauthorization for CPT 95810 (Polysomnography (in-lab attended sleep study)) for member M1008, date of service 2026-12-20 is denied. Reason: Out-of-network provider and Silver HMO has no out-of-network benefits [GEN-002]; No prior home sleep apnea test and no comorbidity that waives it [SLP-02]. The member or provider may appeal within 180 days [GEN-006].

**TC14**: Additional information is required: the requested service could not be matched to a procedure in the policy. Please provide the CPT/HCPCS code [GEN-004].
