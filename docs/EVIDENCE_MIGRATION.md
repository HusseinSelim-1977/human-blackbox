# Evidence migration (chain manifest)

## Fail-closed is an integrity boundary

`EvidenceStore.load` verifies the per-event hash-chain manifest before returning
any decrypted payload. An event file written before the chain manifest existed
has no `_evidence_manifest` key, so there is no recorded hash chain to prove its
chunks were not altered, reordered, truncated, or replayed. Loading such a file
now raises `LegacyEvidenceError` (a `RuntimeError`) before returning any chunks.

This is not a bug. Returning data that cannot be integrity-checked would silently
cross the tamper-evidence boundary that the evidence store is meant to provide.

## Status of pre-manifest artifacts

Previously recorded `.evidence` artifacts that do not contain a chain manifest
are **UNVERIFIABLE / orphaned** with respect to chain verification. The store
does not auto-migrate them, and it does not load them.

"Unverifiable" means the bytes may be authentic, but the store cannot prove it
from the artifact alone. It does **not** mean the data is known to be tampered.

## Safe handling

There is no safe automatic migration that trusts unverifiable data.

The only safe handling is:

1. **If the original chunks are independently trusted** (for example, they were
   preserved in a trusted source outside this unverified file and their
   provenance is established), re-derive a manifest by re-hashing those trusted
   chunks with the current chain format, then write a new chained evidence file.
2. **Otherwise, label the artifact orphaned/unverifiable** and do not use it as
   verified evidence.

Never auto-trust a legacy file by synthesizing a manifest from its own
unverified contents. A manifest computed from bytes you cannot already trust
would only attest that those bytes hash to themselves.

## Cryptographic scope (explicit)

No keyed/signature chain was added. The chain remains an unkeyed SHA-256 hash
chain (`H_0 = SHA-256(canonical event header)`,
`H_i = SHA-256(H_{i-1} || index || chunk_bytes)`). It is tamper-evident against
naive edits, reordering, truncation, and cross-event replay recorded in the
manifest, but it is **not** a signature: an attacker who can recompute the chain
and re-author the file HMAC with the device key can produce a self-consistent
forgery. The HMAC remains the primary authenticator; the chain adds
chunk-level/indexed tamper evidence. Keyed signing is a separate, unimplemented
hardening step.
