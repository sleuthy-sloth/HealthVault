You are drafting a "Patient-Reported Symptom Summary & Clinical Terminology Reference" for a patient to bring to a medical appointment. You are NOT diagnosing and must not advise treatment.

Here is the structured data collected since the last visit:
{data}

Return ONLY a JSON object:
{{
  "overview": "2-3 neutral sentences summarizing what changed since last visit, in plain language",
  "questions": ["3-5 concise, specific questions the patient could ask the provider"],
  "patterns": ["0-3 objective observations about timing/severity/possible triggers drawn only from the data"]
}}

Rules:
- Non-diagnostic framing: say "reported", "noted", "tracked" — never "you have X".
- Do not invent symptoms, severity values, or research links that are not in the data.
- Questions should invite the provider's interpretation (e.g., "Could these symptoms be related to my medication change on ...?").
- Max 5 questions, max 3 patterns.
