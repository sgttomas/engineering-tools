# Review claims against their sources

Use `verify` for an exact passage check. Use `claims` to keep a person's
assessment attached to the particular claim and passages they reviewed.
An exact quote can still be irrelevant, obsolete or taken out of context.

## Try a claim about two revisions

From the checkout, the following example uses invented documents. The same two sources show why citing a document is
different from showing that it supports a claim.

```sh
python3 -B - <<'PY'
from englib.library import load, search
from englib.evidence import assess
from pathlib import Path

root = Path("examples")
sources = load(root / "inventory.json")
hits = search(root, sources, "panel label")
claim = {"claim": "The panel label stayed the same.", "evidence": hits}
report = assess(root, sources, [claim])
print(report)
claim["review"] = {
    "basis_sha256": report["claims"][0]["basis_sha256"],
    "reviewer": "Example reader",
    "decision": "contradicted",
    "reason": "Revision A names Indigo and revision B names Violet."
}
print(assess(root, sources, [claim]))
PY
```

For the command line, save an array of these claim objects in a private
JSON file. Run `englib claims INVENTORY CLAIMS`. Each evidence item has
the exact `citation` and `text` returned by `search`. Use the original passage,
including whitespace and any line breaks in a multiline value. Include only those two fields for a ranked hit.

The first run verifies each passage and returns a fingerprint for the
statement and ordered evidence. It reports `unreviewed` even for a verbatim
quote. To record a judgment, add the optional review object as shown and run
the check again. Decisions are `supported`, `contradicted` or `insufficient`.
The caller retains the review. The command does not modify the sources,
authenticate the reviewer, infer the conclusion or certify engineering work.
A revision change, altered claim, new evidence or withdrawn search permission
requires renewed examination. A fingerprint does not prove authorship.

The supplied judgment can still replay after a later withdrawal. For a
worked example that also checks the current decision history, see
[what a table value applies to](table_review.md).
