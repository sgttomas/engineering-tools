# Engineering Library Tools

Tools for building a reference library from material you control, finding the
source of an answer, and preparing examples for training and evaluating models.

This repository describes the proposed interfaces. It has no software release yet.

## What is a reference library?

A reference library is a collection of sources that you can find, identify by
version and inspect at the point a claim relies on. An existing document manager,
a directory with a catalogue or a database can serve this purpose.

For example, an engineer might have two revisions of a pump manual and a
spreadsheet of test results. A search result should lead back to the particular
revision and page or spreadsheet cell. If a value came from a scanned table, the
engineer should be able to see the original and tell whether anyone checked the
transcription.

## Which pieces do you need?

- **Build and check a library.** Catalogue sources and versions. Extract text
  and tables when needed. Preserve source locations, reading limitations and
  checks. An existing library can supply these records through an adapter.
- **Search and investigate.** Start with word search and links to the originals.
  Related-document search can add suggestions. Check those leads at the source.
- **Prepare training and evaluation data.** Decide which sources may be used for
  each purpose. Group related records before separating training, development
  and independent tests. Keep each example traceable to its evidence.
- **Develop specialist models.** Train and compare candidates using eligible
  examples and independent tests. For an application operator, supply the
  application's operations, test cases and a way to check the outcome.

## A minimal example for splitting sources

A tool that assigns sources to groups can work with a small local inventory.
It does not need to read the underlying documents. These identifiers are invented.

| Source version | Related family | Allowed use |
| --- | --- | --- |
| manual-1 | manual | training |
| manual-2 | manual | training |
| test-sheet-1 | test-sheet | evaluation |
| note-1 | note | excluded |

Keep both versions of the manual together. Reserve the test sheet for independent
evaluation and omit the note. If the sheet is derived from the manual, link
their families and resolve the conflicting uses before assigning either.
Treat unknown permission as excluded. Splitting cannot grant permission.

Making an actual training example takes more than this inventory. A local
adapter must retrieve the permitted material and record its source location.
A page-reading example also needs the page image and an independently checked
reading. A search example needs a question and evidence for the expected answer.

## What belongs here

Contribute reusable software, documentation and invented examples. Keep source
collections, local configuration, indexes, checks on real documents, training
records, prompts, model outputs and weights outside the checkout. Even filenames,
source fingerprints and membership lists can identify a collection.

Users choose their own storage, document groups and access rules. No hosted
collection or account is required by the proposed data model.
