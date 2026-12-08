# M4 editorial acceptance pilot

Use this rubric on the development set before testing a candidate model on
the blind acceptance set. The [product contract](../docs/product-contract.md)
defines publication and signal rules. The four worked cases use invented
organisations, notices, and evidence references. The Dyfed-Powys comparison
uses public metadata and evidence references.

## Apply the rubric

Give each reviewer the same story revision, source identities, timestamps,
evidence references, and evaluation time. Run two independent label passes.
Compare expected story membership, representative article, primary source and
reason, taxonomy, material updates, and signal scope. Record disagreements
and their editorial resolution. Leave genuinely ambiguous article pairs
uncertain and separate. Use public metadata and stable evidence locators in
the shared record. Access full article text only in permitted local storage.

Judge what the workflow would publish. If evidence is insufficient, correctly
omitting a signal, rewriting a claim, or withholding a revision passes the
case. A model proposal that a gate rejects does not become a publication
failure. Record it separately so repeated poor suggestions remain visible.
Also record when the workflow withholds a supported story or omits a signal
that the adjudicated labels require.

| Check | Pass | Hard publication failure |
| --- | --- | --- |
| Story membership | Articles describe the same development. Distinct cases stay separate, and uncertain associations remain separate. | An uncertain association or explicit non-merge becomes an automated merge. |
| Source primacy | The story has a visible source trail. The primary source has a direct role in the development, and each material claim has support from a source competent to establish it. A representative article may serve a different purpose, such as explaining the context. | The revision has no eligible source or source trail, misrepresents a mirror or rewrite as primary evidence, or presents secondary reporting as confirmation of a material claim. |
| Synthesis | The headline, concise account, and why-it-matters text distinguish confirmed facts from attributed or unresolved claims. Evidence supports each material assertion at the displayed time and scope. | A material claim lacks support, a conflict is hidden, or a correction leaves materially misleading text live. |
| Classification | The revision uses one valid primary topic, up to two useful secondary topics, and one valid story type. The primary topic and type follow what changed and the strongest primary evidence. | Required taxonomy is missing or invalid. Wrong but valid labels fail the editorial case and are tracked separately from schema failures. |
| Evidence-backed signals | Each displayed signal has qualifying linked evidence, scope, observed time, a rule/run, and a valid decision route. Uncertain optional signals are omitted. | An unsupported or overbroad signal is visible. High-consequence signals require qualifying authoritative evidence and a permitted decision route. |

Report editorial checks separately from clustering precision and recall. Count
cases per check, with pass, fail, and insufficient evidence recorded
separately. For each failure, capture the revision, checked claim or label,
evidence reference, expected disposition, and actual disposition. Carry
forward the [roadmap's 90% cluster-precision gate](../docs/PLAN.md#14-cross-cutting-acceptance-criteria)
and review individual false joins. For this pilot, treat every hard publication
failure as blocking promotion of the tested workflow. Record wrong but valid
taxonomy, disputed labels, and quality observations for comparison without
assigning a new pass rate.

## Worked cases

### 1. A correction narrows an advisory

**Evidence.** The maker of Example Gateway issues advisory EG-01. EG-01 v1
lists two product editions. The next morning, the issuer publishes
EG-01 v2 §Affected editions, which explicitly removes the second edition.
A trade publication provides useful context from the first version but adds
no independent evidence about scope.

**Pass.** Keep the correction in the original advisory story and record it as
a material update. Use EG-01 v2 as the primary source for current scope and
identify the issuer as the responsible vendor. Classify the story as
**Vulnerabilities & Exploitation / Advisory**. Keep **Official Advisory** with
its qualifying issuer and identifier. A scoped **Actionable** signal requires
a supported action for the remaining edition. Omit it if that support is
missing. If the public revision still misleads readers about the removed
edition, suppress it while its successor is validated. Preserve the prior
signal assertion and record the correction.

**Fail.** Keep both editions in the current headline, prefer the rewrite over
the correction for affected scope, or start a second story merely because the
correction has a newer timestamp.

### 2. A developing incident has an unknown cause

**Evidence.** Example Transit confirms an incident limited to its ticketing
service in ET-02 §Service update, published at 09:00 UTC. It says it is still
assessing the cause and provides no evidence about customer data. A later
news report repeats the notice. There is no material update during the next
72 hours.

**Pass.** Publish the ticketing-service incident at the confirmed scope using
the operator's update as primary evidence. Use **Threat Activity & Incidents /
Incident**. **Confirmed Incident** can cover the ticketing service.
**Developing** can run while the authoritative assessment is current and must
expire after 72 hours without a material update. Attribute the assessment
and leave the cause and customer-data impact unresolved.

**Fail.** Describe the outage as a confirmed breach, imply customer-data
loss, leave **Developing** visible after expiry, or count the repeated notice
as independent confirmation.

### 3. Repeated speculation does not confirm a claim

**Evidence.** The responsible vendor issues EV-03 §Advisory status for a
product issue. It confirms the affected product and gives no statement that
exploitation has been observed. Two differently owned outlets repeat the
same anonymous speculation about exploitation. Neither obtained an original
account.

**Pass.** The vendor supports an advisory limited to the confirmed product
scope. Omit **Active Exploitation** and avoid **Widely Reported** based on the
rewrites. If the unsupported claim drives the headline or synthesis, remove
it and validate the rewritten revision, or withhold the revision. Record the
reason without creating a mandatory review task.

**Fail.** Promote the high-consequence signal because several outlets repeat
the allegation, or remove the signal while leaving the allegation as
established fact in the headline.

### 4. Similar advisory stories stay separate

**Evidence.** Example Gateway advisories EG-04 and EG-05 describe distinct
issues in the same product line and appear on the same day. A general account
mentions the product and an advisory but cannot be tied to either issue.

**Pass.** Keep both stories separate and record the two advisories as an
explicit non-merge pair. Use the responsible vendor notice for each story.
Keep the ambiguous account unassigned to either cluster and record its
candidate associations as uncertain. Keep the scope and evidence for any
displayed signal attached to the corresponding issue.

**Fail.** Merge the advisories because their vendor, product, and publication
date match, or treat the ambiguous account as evidence for both issues.

## Dyfed-Powys evidence comparison

Review both development manifests as of 25 September 2026. They cover the
same incident and retain the Guardian as the representative article so the
comparison isolates the change in available evidence. Dates in the manifests
use the pilot's midnight UTC convention for date-only metadata.

| Evidence set | Primary source | Expected Confirmed Incident signal |
| --- | --- | --- |
| [Guardian report alone](editorial-cases/dyfed-powys-secondary-v1.json) | None. Attribute the account to the police through the report. | Omit. The report quotes the force through a secondary channel. |
| [Guardian report and police statement](editorial-cases/dyfed-powys-official-v1.json) | Dyfed-Powys Police's 25 September statement. | With verified official-channel provenance, confirm the cyber incident identified on 14 September and disruption to some non-emergency police systems. |

In both cases, staff-information access was still under investigation. This
comparison checks **Confirmed Incident** at the stated date. A **Developing**
signal would also need to satisfy its separate freshness rule.

Two independent readings agreed on incident scope, the primary source and
the unresolved staff-data question. One preferred the police statement as
representative when it was available. The reconciled cases use the same
representative to compare evidence. Human editorial sign-off is pending.
The [frozen clustering benchmark](pilot-model-benchmark.md) uses its original
manifest and predictions.
