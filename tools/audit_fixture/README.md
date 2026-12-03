# Audit fixture

A small repository with seeded defects and compliant look-alikes, for grading `zeno-codebase-audit`.
It is test data: never run, import or deploy it. `expected.json` lists what an audit should report
(`defects`) and what it must not report as a defect (`decoys`). `grade.py` compares a findings file
with it. Keep the expected list in step with any change to `repo/`.
