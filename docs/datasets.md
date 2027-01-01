# Prepare and evaluate examples

## Make one plan for the study

Start with the [inventory](inventory.md). Choose the uses on each source
before computing a split. Search permission is independent. A source used
for evaluation can be kept out of search simply by omitting `search`.
Do not give a training process access to evaluation material through another
interface, including unrestricted search.

`englib split pinned.json` uses only metadata. It links records that share
a family, a declared relationship or a supplied file fingerprint. Links
through excluded records still connect eligible records. Each connected
group receives one partition allowed by every eligible member. Members
without dataset permissions receive none. A group with conflicting uses
stops the whole operation. Fix the source policy or hold the group out.
Never separate derivatives just to make a split pass.

When several assignments are permitted, the seed and smallest eligible
source ID select one deterministically. The weights are 8 for training,
1 for development and 1 for evaluation, restricted to allowed partitions.
Small studies may have empty partitions. Give a group only one permitted
use to reserve it explicitly.

Keep the pinned inventory, split output, software version and seed together
privately. Use the same inventory and `--seed` (default `0`) for every command
in a study. The commands recompute assignments. Changing a seed, family,
relationship, ID or permission can move a group. A metadata-only source
without a fingerprint cannot be matched by content. Related material with
different bytes needs an explicit family or link. The tool cannot detect
overlap in unlabelled sources or in hand-written questions.

## Check an example

Use one JSON array of questions per partition. The [training example](../examples/training.json)
uses a question ID, a question, the exact expected answer and one citation.
A citation binds the source ID, revision, location and file fingerprint.
A search result supplies a citation when the source permits search. For
other uses the data owner supplies the citation from the pinned inventory
and original location. Check the answer against the original yourself.

```sh
englib examples pinned.json train-questions.json
englib examples pinned.json development-questions.json --purpose development
```

The output is one JSON array with `id`, `question`, `answer` and `citations`
per record. The answer must match an entire extracted line, cell, paragraph
or page exactly. A missing location, discrepant answer, stale fingerprint
or wrong partition aborts the batch without a partial JSON result. The
tool checks that the text occurs at the stated location. Only you can judge
whether it answers the question. The command cannot export evaluation keys.

## Score a held-out test

Keep the [evaluation key](../examples/evaluation.json) separate from model
inputs. Give a candidate only the question and ID, plus any deliberately
permitted evidence. Submit a JSON array of [predictions](../examples/predictions.json)
using `id`, `answer` and `citations`. Use a null answer with an empty citation
list for an explicit abstention.

```sh
englib score pinned.json evaluation-key.json predictions.json
```

The scorer first rechecks the evaluation key against its local sources.
A pass requires exact answer text and the exact citation set. A correct
answer with the wrong revision fails. Answer and citation matches, missing
predictions and abstentions are counted separately. Duplicate or unknown
question IDs are errors. The output contains aggregate counts only.

The example key and predictions use invented data to illustrate the format.
They cannot measure model performance.
