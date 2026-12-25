# Threats: who can send what, and what must never happen (#85, D26)

The brief of M1.1's full check. Each row names what a caller or a release file controls and what must never happen.
Two attackers work on each row, apart, with the contract (`spec/openapi.yaml`, also served at `/openapi.json`), the
running service and this page only. Which test holds each row, and what the attack found, are added after the attack.

## What a caller controls

- **Routes:** every path of the contract, A1, A2, A4, A5, P1 and P5, by GET and HEAD, and any other method.
- **Path parts:** `{t}`, `{v}` (with `@`) and `{code}`, written any way: encoded (`%00`, `%2F`, non-ASCII,
  overlong), empty, long.
- **Query:** `view`, `cursor`, `maxDepth`, `kind`, `direction`, unknown parameters, a parameter given twice.
- **Headers:** `If-None-Match`, `traceparent`, `Origin` and preflight headers, and any other header.
- **Release files** (the loader, run by an operator): an NCIt `Thesaurus.owl`, its
  `subset_cumulative_history_<v>.zip`, and caDSR's `releasedCDEsXML-OD.zip`, given to `oncospec build`.

## Rows

| Row | What must never happen |
| --- | --- |
| 1. Cost | A small request makes the service do work far beyond what its answer needs. A parameter at 4N costs much more than 4 times its cost at N, or an unclear or missing limit serves more rows instead of a refusal. |
| 2. Cursors and forged values | A cursor that was forged, replayed, taken from another list, release or filter, or changed in any part is followed. A value at or past an integer bound, malformed or over-long input, or an injection through a path part, a cursor or a filter changes what is read. The service answers 500 or echoes input unsafely. |
| 3. Caches across two releases | One content state answers for another: `current` after an activation, or a pinned release, served from an entry, `ETag` or `Cache-Control` of the other. |
| 4. Errors and logs | A failure is anything but an RFC 9457 problem of the contract's closed list. An answer, or a log line a caller can cause, shows a stack, SQL, a path or a secret. |
| 5. The loader | A damaged or hostile release file (truncated, oversized, malformed, crafted, entity expansion, an external entity or DTD, a zip bomb, member names with paths or links, a member of the wrong name, an HTML page in place of the file) builds a state, leaves a partial one, changes a published one, extracts a file by its name, or makes the build fetch anything from the network. |
| 6. Correctness | An answer of M1.1 differs from the release file: content invented, defaulted, dropped or changed. |
| 7. Cross-origin | An `Origin` gets more than the contract allows, or credentials are allowed. |

Rows 3 and 5 run against a scratch database and scratch state directories, never the shared ones. Row 1's times count
only on a quiet machine; its row counts do not depend on load.

## Gaps said openly, not attacked now

- Slow or very many connections and oversized headers: a front door takes them over on AWS (D24).
- What a contract-only attacker cannot see: that the reader role cannot write, and that no secret reaches a log. Each
  gets the test that holds it on this page after the attack.
- What stays unproven: an attack finds faults, it cannot show there are none. Every gap found is named here.
