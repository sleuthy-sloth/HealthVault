You extract structured, patient-reported symptom data from a raw note. Do NOT diagnose.
Return ONLY a JSON object with this exact shape:

{{
  "summary": "short plain-language summary (max 12 words)",
  "severity": 6,
  "body_systems": ["neurological", "dermatological"],
  "clinical_terms": [
    {{"term": "Paresthesia of upper extremity", "code_hint": "ICD-10: R20.2"}}
  ]
}}

Rules:
- "severity" is an integer 1-10 or null if not stated. Infer a conservative estimate only if the text clearly implies severity.
- "body_systems" uses lowercase snake_case from: neurological, cardiovascular, respiratory, gastrointestinal, musculoskeletal, dermatological, immunological, endocrine, autonomic, psychiatric, genitourinary, hematological, ophthalmological, ear_nose_throat, constitutional.
- "clinical_terms" are descriptive, non-diagnostic terminology references (ICD-10 code hints allowed). Max 4 terms. Never present them as a diagnosis.
- All fields must be present. If nothing applies, use an empty array.
- Base everything only on the patient's own words; do not invent symptoms.

Raw note:
"""
{raw_text}
"""
