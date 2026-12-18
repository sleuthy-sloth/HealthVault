# Clinical terminology reference (non-diagnostic)

These hints are used by HealthVault to help you describe what you are experiencing. They are **not a diagnosis**.

- This table is the **allowlist**: the Hub only accepts LLM-suggested terms that appear here (or in the built-in table in `backend/app/services/terminology.py`, which mirrors this file). Anything else — including an actual diagnosis — is dropped and flagged on the note as `unverified_terms_dropped`. Code hints always come from this table, never from the model.
- To allow a new descriptive term, add a row here in your vault copy. Keep terms descriptive (symptoms/signs), never diagnostic.
- Severity is patient-entered only: the Hub reads it from your own words ("6/10") and never lets the model infer it.
- All generated reports carry: **"Patient-Reported Symptom Summary & Clinical Terminology Reference — not a medical diagnosis."**

| Patient wording | Reference term | Code hint |
| --- | --- | --- |
| tingling, pins and needles, numb | Paresthesia of skin | ICD-10: R20.2 |
| flushed cheeks, redness | Flushing | ICD-10: R23.2 |
| rash, hives, itch | Rash and other nonspecific skin eruption | ICD-10: R21 |
| swelling, swollen, puffy | Localized swelling | ICD-10: R60.0 |
| dizzy when standing, lightheaded, vertigo | Dizziness and giddiness | ICD-10: R42 |
| headache, migraine | Headache | ICD-10: R51 |
| tired, exhausted, fatigue | Malaise and fatigue | ICD-10: R53 |
| queasy, sick to stomach | Nausea | ICD-10: R11.0 |
| vomiting, throwing up | Vomiting | ICD-10: R11.2 |
| racing heart, pounding | Palpitations | ICD-10: R00.2 |
| short of breath, breathless | Shortness of breath | ICD-10: R06.02 |
| faint, passed out, blacked out | Syncope and collapse | ICD-10: R55 |
| joint pain, muscle pain, stiff | Pain in joint / myalgia | ICD-10: M25.5 / M79.1 |
| brain fog, can't focus, memory | Disturbance of attention and concentration | ICD-10: R41.840 |
| chest pain, pressure in chest | Chest pain, unspecified | ICD-10: R07.9 |
| blurred vision, sensitive to light | Disturbance of vision | ICD-10: H53.8 |
| anxiety, panic, nervous | Anxiety and nervousness | ICD-10: R45.0 |
| fever, chills, sweating, hot | Fever / chills / sweating | ICD-10: R50.9 / R61 |
| appetite change, weight change, thirst | Change in appetite / weight | ICD-10: R63.4 / R63.0 |
| cramp, spasm, twitch, tremor | Cramp / spasm / tremor | ICD-10: R25.2 / R25.1 |

Keep showing up to appointments with notes the way you write them; these terms are only a shared vocabulary to make the conversation easier.
