# Bounded three-source ingestion proof

`uv run --locked --offline poe -q live-source-smoke` explicitly enables real
feed and article requests in the verified isolated development topology.
It is not a production deployment or unattended collector. The default
synthetic task continues to make no external requests.

## Fixed source plan

| Class | Feed | Provider reference |
| --- | --- | --- |
| Authority | [CERT-EU advisories](https://cert.europa.eu/publications/security-advisories-rss) | [Official feed announcement](https://cert.europa.eu/blog/read-feed-and-lead-fresh-features-for-our-cyber-fans) |
| Vendor | [Jenkins security advisories](https://www.jenkins.io/security/advisories/rss.xml) | [Official advisory index](https://www.jenkins.io/security/advisories/) |
| Research | [Cloudflare DDoS research](https://blog.cloudflare.com/tag/ddos/rss) | [Official topic index](https://blog.cloudflare.com/tag/ddos/) |

The reviewed provider hosts are `cert.europa.eu`, `www.jenkins.io` and
`blog.cloudflare.com`. The DNS fixture forwards only those exact names and the
existing `example.com` prerequisite, retaining A and AAAA answers through the
fixed approved resolver. It does not add subdomains, CNAME targets, providers
or private resolver fallbacks automatically.

## Work and evidence bounds

The task runs the synthetic enforcement, pipeline, managed restart and transit
checks before live ingestion. It then permits at most three durable feed-job
attempts and three selected article-job attempts. DNS, connection and redirect
activity retains the transport's separate finite bounds.

One eligible HTTPS article is selected deterministically per source through
its actual feed entry, article and canonical-URL lineage. All selections are
fixed before article processing. Unselected, unattempted jobs belonging to the
proof are deferred in its disposable database; no continuous scheduler or
worker starts. A provider or selected article failure stops the proof without
substitution, a retry loop, a new provider or a retrieval bypass.

A pass requires a successful fetch, nonempty current immutable content version,
correct source provenance and a genuine full-text search hit for each article.
Search tokens are derived privately from extracted text. A filtered inventory
listing alone is insufficient. Challenge, access-denied and consent pages are
not accepted as articles. Returned article redirect and final hosts must remain within
the reviewed provider host set under the normal bounded transport checks. The
current feed-poll record retains the requested feed URL and outcome, not a
durable final-URL/redirect chain; this proof does not claim that extra feed
evidence.

## Privacy and scope

Only aggregate results leave the fixture. Live article URLs, titles, IDs,
hashes, text, search tokens and detailed processing history stay in private
memory or the disposable volume. They are not test fixtures, log artifacts,
committed verification records or publication content. The runner removes its
owned containers, logs, networks, images, volume and temporary files on every
outcome.

This proof can complete the three-source inventory exit check only after all
three source classes and cleanup pass. Production runtime readiness, unattended
fetching, target deployment controls and retention/backup operation remain
separate work. See [the isolation and transit proof](isolated-retrieval.md).

The result also contains fixed integer failure counters for fetch, content,
provenance, search, selection and unexpected errors. The private probe returns
only a known category on failure; raw errors and real article values never
become public output. These counters identify the stage of a new bounded
measurement, not the cause of a prior run whose private history was removed.
They do not authorize retries or source substitutions.

When the selected article's job, job attempt and fetch record agree, the proof
can report a fixed subcategory for an HTTP-status rejection, a dependency
failure, a retrieval-policy rejection or an extraction failure. Unknown or
inconsistent evidence uses the generic fetch category. At most one aggregate
failure counter is set. The proof emits no raw code, HTTP status or article
identifier. The dated checkpoints below retain their original results.

## Verification checkpoint

On 2026-10-28, one quiet bounded invocation returned failure after three feed
attempts and three selected article attempts. Two source classes and two
full-text search checks passed. Cleanup passed. No retry, replacement article
or provider substitution was made.

This does not complete the three-source exit check. The privacy boundary
removed live article details, processing history and logs with the disposable
storage, so this checkpoint makes no claim about the cause of the incomplete
result. Further investigation needs a separately bounded run under the same
controls, not a success assertion based on partial results.

The implementation passed 1,415 automated tests with no skips, including four
PostgreSQL preflight cases using synthetic data and the actual private proof
program. Those tests verify the tool's bounds and database logic; they do not
substitute for the missing real-source result.

## Categorized diagnostic checkpoint

After adding fixed failure counters and six synthetic PostgreSQL category
preflights, one separately reviewed fresh invocation used the same fixed plan.
On 2026-10-28 it returned failure after three feed attempts and three article
attempts, with two source classes and full-text checks passing. It reported one
fetch-category failure, zero content/provenance/search/selection/unexpected
failures, and successful cleanup. No substitution, fallback or automatic retry
loop was used; no further live invocation followed this measurement.

This identifies the new result's failed stage, not an HTTP status or provider
cause. It does not recover the first run's discarded history. The three-source
exit check remains open. The updated offline gate passed 1,438 tests with no
skips, including six PostgreSQL category preflights; dependencies are unchanged
from the prior clean advisory and package checks.

## Follow-up diagnostic checkpoint

On 2026-11-28, one bounded invocation of the original Ubuntu plan recorded three
feed attempts, two article attempts, one source class passing and one
body-derived full-text search check passing. The run recorded one
`fetch_http_status` failure, zero other failure counters, and successful
cleanup. The remaining article was not attempted after the verifier stopped.
This reports an HTTP response rejection. The exact status and provider cause
are unknown.

The offline Python suite passed 1,448 tests with 95.52% coverage against a new
disposable PostgreSQL cluster. The three-source exit check remains open.
The fixed source order places that failure in the Ubuntu vendor slot. Canonical
[recommends its structured data feeds for automated consumption](https://documentation.ubuntu.com/security/security-updates/osv/).
The reviewed HTML proof now uses the Jenkins Project's
[documented advisory RSS feed](https://www.jenkins.io/security/for-administrators/)
and its same-host first-party advisory pages. Source selection and request
bounds are unchanged.

## Jenkins source-plan checkpoint

On 2026-11-28, one bounded run with the reviewed Jenkins source plan recorded
two feed attempts, zero article attempts and successful cleanup. The verifier
reported one generic failure. The attempt count confirms the vendor feed job
was claimed, while the research feed job and all article jobs were never
claimed. A separate read of the public RSS feed gave 105 entries that the local
parser accepted. The generic result gives no outcome for the vendor feed job
and no cause for the run failure.

The replacement source plan passed 1,448 offline tests with 95.52% coverage.
The three-source exit check remains open.

The verifier now reports fixed feed categories for retrieval failure, parser
rejection, a successful poll with no source-linked article, and insufficient
feed evidence. Specific failures require consistent records for the owned
feed, job, terminal attempt and poll. A worker exit still stops the proof.
No provider response or raw database value leaves the fixture.

One diagnostic run with feed categories again recorded two feed attempts,
zero article attempts and successful cleanup. It reported insufficient feed
evidence. A separate, wholly synthetic 105-item poll reproduced a PostgreSQL
failure while enqueueing the discovered articles. PostgreSQL could not infer
the partial deduplication index from the enqueue conflict clause once it used
a generic plan. The synthetic reproduction gives a concrete queue defect.
The live fixture did not preserve enough evidence to identify the cause of
its prior failure.

The queue insert now uses the fixed predicate from the deployed partial index.
The forced-generic-plan regression reproduced the failure on the prior code
and passed with the fix. The synthetic 105-item poll also committed all 105
feed-entry, article and retrieval-job records with the fix.

The post-fix bounded run recorded three feed attempts, three article attempts,
two source classes passing, two body-derived search checks passing, and
successful cleanup. One HTTP response rejection stopped the research-slot
article verification. The fixed run order and completed checks establish that
CERT-EU and Jenkins passed. The exact status and reason for the SANS ISC
article rejection remain unknown. The offline Python suite passed 1,462 tests
with 95.60% coverage.

SANS ISC publishes separate title-only and full-text diary RSS feeds. The
current proof requires an independently fetched HTML article. An RSS-body
ingestion path would need its own provenance and search checks. Review an
independent research publisher for the current HTML proof.

## Cloudflare research source plan

The Cloudflare DDoS research topic publishes an official RSS feed and
first-party HTML reports on the same HTTPS host. The published crawler
guidance permits search indexing on those public paths. A metadata-only
preflight parsed 20 entries with links on that exact host. The bounded proof
uses the same article selection, transport rules and attempt limits.

The bounded run on 2026-11-28 passed. CERT-EU, Jenkins and Cloudflare each
produced a source-linked immutable content version and a body-derived
full-text search hit. The runner recorded three feed attempts, three article
attempts, three source checks, three search checks, zero failure counters and
successful cleanup. This completes the isolated three-source inventory check.
The [managed Docker rehearsal](isolated-retrieval.md#managed-profile-on-disposable-docker) records the subsequent local runtime verification.
