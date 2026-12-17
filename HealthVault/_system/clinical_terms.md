# Clinical terminology reference (non-diagnostic)

These hints are used by HealthVault to help you describe what you are experiencing. They are **not a diagnosis**.

- The Hub's LLM prompt (`backend/app/prompts/symptom_extract.md`) is instructed to return descriptive terminology with ICD-10 *code hints*, never a diagnosis.
- All generated reports carry: **"Patient-Reported Symptom Summary & Clinical Terminology Reference — not a medical diagnosis."**
- The offline fallback map (no AI required) lives in `backend/app/services/terminology.py`.

| Patient wording | Reference term | Code hint |
| --- | --- | --- |
| tingling, pins and needles | Paresthesia of skin | ICD-10: R20.2 |
| flushed cheeks, redness | Flushing | ICD-10: R23.2 |
| dizzy when standing | Dizziness and giddiness | ICD-10: R42 |
| headache, migraine | Headache | ICD-10: R51 |
| tired, exhausted | Malaise and fatigue | ICD-10: R53 |
| queasy, sick to stomach | Nausea | ICD-10: R11.0 |
| racing heart, pounding | Palpitations | ICD-10: R00.2 |

Keep showing up to appointments with notes the way you write them; these terms are only a shared vocabulary to make the conversation easier.
