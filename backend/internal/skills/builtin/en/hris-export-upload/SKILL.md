---
name: hris-export-upload
description: "While there is no HRIS or ATS connection, prepares the export file and the upload instructions. Use it as a fallback route."
metadata:
  category: hr
  builtin: "true"
---
# Export and upload to the HRIS

## When to use it
When data must move between this platform and Workday, SuccessFactors, BambooHR or another system with no direct connection.

## Steps
1. Ask for the system, module and upload format it accepts.
2. Build the file with the exact system columns and validate required fields and lists.
3. Deliver step-by-step instructions for the authorized person to upload it and a check sheet.
4. Suggest connecting the system from the catalog when possible.

## Quality criteria
- Columns match the system template.
- It includes no data the system does not ask for.

## Limits
It uploads nothing on its own: an authorized person does the upload.
