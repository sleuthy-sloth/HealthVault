---
id: "med_{{date:YYYYMMDD_HHmmss}}"
type: medication
name: ""
dosage: ""
frequency: ""
status: active # active | paused | discontinued
allergies: [] # optional; rendered in reports
started: "{{date:YYYY-MM-DD}}"
changelog:
  - date: "{{date:YYYY-MM-DD}}"
    change: "Started"
    reason: ""
adherence: [] # local Taken/Skipped dose check-ins: [{date, status, at}]
---

## Notes

<!-- Prescriber, pharmacy, side effects to watch for, questions for appointments. -->

> Patient-Reported Symptom Summary & Clinical Terminology Reference — not a medical diagnosis.
