# M4 public development pilot

The fixed pilot contains 15 public article references across 13 stories. It
exercises the corpus format, clustering baseline and editorial evidence
decisions. It has two independent agent label passes and a source-based
reconciliation. Human editorial sign-off is pending. All stories are in the
development split and must stay out of any blind acceptance set.

## Reproduce the sample

Use the two candidate manifests referenced below. `P` and `B` are one-based
record positions with leading zeroes. Copy these rows in the listed order.

| Input | Rows |
| --- | --- |
| [First availability batch](candidate-pilot-2026-10.json) | P01, P02, P03, P04, P06, P07 |
| [Second availability batch](candidate-batch2-2026-10.json) | B01, B05, B06, B08, B09, B10, B11, B12, B15 |

The pilot fixes a purposive subset of the existing availability candidates
before labelling. It covers same-event authority and newsroom pairs,
similar-but-distinct developments, original research, engineering changes,
policy and a developing UK incident. The window and seed come from the
[full selection plan](selection-2026-10.md). Exact row selection uses the
fixed table, so the seed plays no role in this pilot draw.

Copy the publisher, ownership group, category and headline from the
candidate rows. Preserve the recorded calendar day and use midnight UTC as
the schema representation of date-only metadata. These values carry no
within-day ordering, time zone or independent elapsed-time assurance.
P07 uses the current ESET destination after the original article URL
redirects.

## Labelling and evidence

The first pass inspected the selected public sources. The second pass worked
independently from candidate metadata. Both passes agreed on article
membership. The manifest keeps per-story notes explaining the differences
in representative article, scope, update status and taxonomy.

- For the two multi-source advisory stories, prefer the CERT-EU article as
  representative. Its scope and exact issue identifiers justify that choice.
  The vendor notices are outside the pilot. The newsroom rewrite on the
  NetScaler story is a material reporting update because the page explicitly
  labels it as one. Date-only metadata provides no inferred chronology.
- The second pass marked the npm campaign and the earlier GitHub supply-chain
  engineering post as potentially related based on metadata. The earlier
  first-party post reports broad defensive changes and the later research
  documents a specific observed campaign. They remain an explicit non-merge.
- The Dyfed-Powys story preserves the distinction between the incident report
  and unresolved staff-information access. The only article in the sample is
  a secondary account, so no Confirmed Incident or Developing signal is set.
  The frozen benchmark uses the representative article in its required
  primary-source field. The [editorial comparison](editorial-acceptance.md#dyfed-powys-evidence-comparison)
  records that absence explicitly and reviews the original police statement
  in a separate case.
- Active Exploitation labels for the two advisory stories apply only to the
  identifiers that CERT-EU explicitly links to observed exploitation. A
  newsroom headline or a cluster match alone cannot supply that evidence.
- The GitHub SSH changelog is now marked retired. It records what GitHub
  announced on its publication date. The exact current requirements and
  rollout need current primary documentation.

## Coverage gaps

There are two positive cross-source pairs, eight explicit non-merges and
eleven single-source stories. The pilot covers four primary topics.
Research publications in this sample primarily describe threat activity,
so Research & Tools still needs representative examples. Policy & Strategy
also needs broader coverage. The availability batches leave gaps in
syndicated and same-ownership reports, competing accounts, opinion versus
news, and resolved editorial corrections. Add those cases during the
full 150-article collection. Freeze and independently adjudicate the
10-story acceptance split before tuning on development results.

The [pilot manifest](pilot-v1.json) contains public metadata, labels and short
evidence references. Keep full article bodies and private processing history
out of the repository.
