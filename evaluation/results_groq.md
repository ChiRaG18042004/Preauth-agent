# Evaluation results

Run on 14 synthetic cases, LLM provider: `groq`.

| Metric | Value |
|---|---|
| Decision accuracy | 100% |
| Mean citation recall (expected rule ids cited) | 100% |
| Guardrail pass rate | 100% |
| Mean latency | 2415.9 ms |
| LLM model | `openai/gpt-oss-120b` |
| Answers written by the LLM (passed guardrails) | 12 of 14 |
| Answers that fell back to the template | 2 (of which 2 after a guardrail rejected the LLM answer) |
| LLM-extracted facts kept / rejected by guardrails | 24 / 1 |

| Case | Scenario | Expected | Actual | Citations | Guardrails | Answer by | LLM facts kept / rejected |
|---|---|---|---|---|---|---|---|
| TC01 | MRI lumbar spine after 8 weeks of conservative care | APPROVE | ✅ APPROVE | GEN-001, GEN-002, GEN-004, GEN-005, IMG-LS-01, IMG-LS-02 | pass | llm:groq | 2 / 1 |
| TC02 | MRI lumbar spine too early, red flags explicitly negated | DENY | ✅ DENY | GEN-006, IMG-LS-02 | pass | llm:groq | 2 / 0 |
| TC03 | MRI lumbar spine with cauda equina red flag (waiver) | APPROVE | ✅ APPROVE | GEN-001, GEN-002, GEN-004, GEN-005, IMG-LS-01, IMG-LS-02 | pass | llm:groq | 1 / 0 |
| TC04 | MRI knee without the required prior X-ray | REQUEST_INFO | ✅ REQUEST_INFO | GEN-004, GEN-006, IMG-KN-02 | pass | template (guardrail retry) | 1 / 0 |
| TC05 | Total knee arthroplasty meeting all criteria | APPROVE | ✅ APPROVE | GEN-001, GEN-002, GEN-004, GEN-005, ORT-TKA-01, ORT-TKA-02, ORT-TKA-03, ORT-TKA-04, ORT-TKA-05 | pass | llm:groq | 4 / 0 |
| TC06 | Total knee arthroplasty with BMI above limit | DENY | ✅ DENY | GEN-006, ORT-TKA-04 | pass | llm:groq | 3 / 0 |
| TC07 | Bariatric surgery under Silver HMO (plan exclusion) | DENY | ✅ DENY | GEN-005, GEN-006 | pass | llm:groq | 3 / 0 |
| TC08 | Bariatric surgery missing psychological evaluation | REQUEST_INFO | ✅ REQUEST_INFO | BAR-04, GEN-004, GEN-006 | pass | template (guardrail retry) | 3 / 0 |
| TC09 | Cosmetic rhinoplasty | DENY | ✅ DENY | GEN-006, PLS-RH-01 | pass | llm:groq | 0 / 0 |
| TC10 | Adalimumab after methotrexate failure | APPROVE | ✅ APPROVE | GEN-001, GEN-002, GEN-004, GEN-005, RX-ADA-01, RX-ADA-02, RX-ADA-03 | pass | llm:groq | 3 / 0 |
| TC11 | Colonoscopy (not on preauthorization list) | APPROVE | ✅ APPROVE | GEN-001, GEN-002, GEN-003, GEN-005 | pass | llm:groq | 0 / 0 |
| TC12 | Coverage lapsed before date of service | DENY | ✅ DENY | GEN-001, GEN-006 | pass | llm:groq | 1 / 0 |
| TC13 | In-lab sleep study, out-of-network on HMO | DENY | ✅ DENY | GEN-002, GEN-006, SLP-02 | pass | llm:groq | 1 / 0 |
| TC14 | Ambiguous procedure description, no code | REQUEST_INFO | ✅ REQUEST_INFO | GEN-004 | pass | llm:groq | 0 / 0 |

## Answers

**TC01**: Your request for MRI lumbar spine without contrast is approved. All required criteria were met, including active coverage [GEN-001], in‑network provider [GEN-002], no plan exclusions [GEN-005], required clinical notes [GEN-004], a covered indication [IMG-LS-01], and sufficient conservative therapy [IMG-LS-02].

**TC02**: Your request for an MRI lumbar spine without contrast was denied because the required six weeks of conservative therapy was not documented; only two weeks were provided. All other coverage criteria were met, but the failure of [IMG-LS-02] triggers a denial.

**TC03**: Your request for an MRI lumbar spine without contrast has been approved. All required criteria were met, including active coverage [GEN-001], in‑network provider [GEN-002], no plan exclusions [GEN-005], required documentation [GEN-004], a covered indication [IMG-LS-01], and the conservative‑therapy requirement was waived due to a red‑flag finding [IMG-LS-02].

**TC04**: Additional information is required before a decision on CPT 73721 (MRI knee (lower extremity joint) without contrast) for member M1004, date of service 2026-12-20: Missing document(s): xray_report [IMG-KN-02]. Please resubmit with the missing information within 14 calendar days [GEN-004]. This is not a denial [GEN-006].

**TC05**: Your request for total knee arthroplasty has been approved. All required criteria were met, including active coverage [GEN-001], in‑network provider [GEN-002], covered indication [ORT-TKA-01], radiographic severity [ORT-TKA-02], failed conservative management [ORT-TKA-03], acceptable BMI [ORT-TKA-04], and required documentation [GEN-004, ORT-TKA-05].

**TC06**: Your request for total knee arthroplasty was denied. The denial is due to the patient’s body mass index exceeding the allowed limit (BMI = 42.3) per rule [ORT-TKA-04].

**TC07**: The pre‑authorization request is denied because the procedure (CPT 43644) is excluded under the member’s Silver HMO plan [GEN-005]. All other eligibility criteria were satisfied.

**TC08**: Additional information is required before a decision on CPT 43644 (Laparoscopic gastric bypass (bariatric surgery)) for member M1004, date of service 2026-12-20: Missing document(s): psych_evaluation [BAR-04]. Please resubmit with the missing information within 14 calendar days [GEN-004]. This is not a denial [GEN-006].

**TC09**: The request was denied because the submitted diagnosis (Z41.1) is not a covered indication for rhinoplasty under the cosmetic exclusion rule [PLS-RH-01]. All other eligibility criteria were met.

**TC10**: Your request for the Adalimumab injection is approved. Coverage is active on the service date [GEN-001], the provider is in‑network [GEN-002], and required documentation including clinical notes and TB screening was received [GEN-004][RX-ADA-03]. The indication (M05.79) is covered [RX-ADA-01] and step‑therapy requirements have been satisfied [RX-ADA-02].

**TC11**: Your request for a diagnostic colonoscopy has been approved. Coverage is active on the service date [GEN-001], the provider is in‑network [GEN-002], the service is not excluded by your plan [GEN-005], and the CPT code is not on the pre‑auth list [GEN-003].

**TC12**: Your request for an MRI lumbar spine without contrast has been denied because your coverage was not active on the date of service. This decision is based on rule [GEN-001].

**TC13**: The request was denied because the provider is out-of-network and the plan does not cover out-of-network services [GEN-002], and because a home sleep test was not performed prior to the in‑lab study as required [SLP-02]. All other criteria were met, but these unmet requirements result in denial.

**TC14**: Additional information is required to process this request. Please provide the CPT/HCPCS procedure code for the requested service. This is needed per [GEN-004].
