---
expect:
  title: string
---
{"error":{"code":"manual_steps_undecided","message":"This spec hands some checks to a person, so nothing was created. Show the user each quoted line in details.findings and ask which they choose: keep, remove or automate. Then send the same call again with manualSteps. Do not choose for the user, and never choose keep on their behalf.","details":{"findings":[{"ac":2,"section":"Test Plan","line":"- AC2: E2E/manual check"}],"choices":[{"value":"keep","meaning":"A person signs the criterion off before merge; it is tagged [human sign-off]."},{"value":"remove","meaning":"The step leaves the spec and is listed in a Post-deploy note."},{"value":"automate","meaning":"The Planner rewrites the step as an automated test."}],"input":"manualSteps"}}}