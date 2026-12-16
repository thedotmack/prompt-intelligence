# Prompt Intelligence

Which parts of a request did an agent finish, and what evidence supports each claim? Prompt Intelligence records the request, the reviewer’s decisions and the evidence for each intention in a local JSON Lines file. It can also track whether a change to a skill helped on a later run.

The package includes a [reviewer skill](prompt_intelligence/skills/prompt-intelligence/SKILL.md) and a report you can run without a model. It runs on Python 3.10+ with no third-party runtime dependencies.

## Try a review

From a checkout, run this example with Python. To use the package elsewhere, install it with `python3 -m pip install .` in a virtual environment.

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from prompt_intelligence import record
from prompt_intelligence.report import render, report

with TemporaryDirectory() as directory:
    ledger = Path(directory) / "example.jsonl"
    record(ledger, "intention", source="demo", run_id="r1",
           intent_id="I01", intent_version=1, text="Let the previous client read the new export without changes.")
    record(ledger, "verdict", source="demo", run_id="r1", stage="test",
           review_type="stage", decision="accept", reason="The unchanged client read the exported records correctly.",
           assessments={"I01": {"status": "verified", "evidence_ids": ["test-42"]}})
    print(render(report(ledger, "r1")))
```

The report shows the reviewer’s verdict and an illustrative reference, `test-42`. In a real review, inspect the referenced evidence. A successful read leaves writing unverified. Keep ledgers and reports private because they can include user requests and corrections.

## Use it in a host

The [API and CLI guide](prompt_intelligence/README.md) covers the record types, retries, skill history and reports. [CMEM Build](https://github.com/thedotmack/cmem-build) bundles a pinned copy. Other hosts can use this package independently.

Run the tests with `python3 -m unittest discover -s tests -v`. See the [changelog](CHANGELOG.md) for compatibility notes.
