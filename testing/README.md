# Device benchmark protocol (`:testing`)

**Current status: TBD / unmeasured.** This checkout has no target hardware, no
real device run and no performance results for v2. This module ships a schema,
a TBD-only template, and pure validation/reporting helpers; it never runs a
device, app or model, never downloads anything, and never invents a number.
The helpers report only what an operator supplies.

## Files

| Path | Purpose |
| --- | --- |
| `src/main/assets/benchmark.schema.json` | JSON Schema (2020-12) defining the required record fields and types. No thresholds or measured values. |
| `src/main/assets/benchmark.template.json` | Operator copy-from template. Every unmeasured field is `"TBD"`, `null` or `[]`. |
| `src/main/kotlin/com/humanblackbox/testing/BenchmarkProtocol.kt` | Pure Kotlin validation (`validateBenchmarkRecord`) and human-readable reporting (`formatBenchmarkReport`). |
| `src/main/kotlin/com/humanblackbox/testing/BenchmarkHarness.kt`, `BenchmarkHelpers.kt` | Existing local wall-clock helpers; their output is "supplied measurement" text, not a device result. |
| `src/test/kotlin/com/humanblackbox/testing/BenchmarkProtocolTest.kt` | JUnit checks for missing fields, TBD states and TBD report wording. |

## Required record fields

| Field | Type | Meaning |
| --- | --- | --- |
| `schema_version` | string | Must equal `BenchmarkProtocol.SCHEMA_VERSION` (`1.0.0`). |
| `record_id` | string / null | Operator's identifier for the run. |
| `device_model` | string / null | Operator-supplied target hardware model. |
| `os_version` | string / null | Operator-supplied Android version and build. |
| `app_version` | string / null | Operator-supplied app or build identifier under test. |
| `model_ids` | object | `audio`, `motion`, `vision`, `fusion` model identifiers or local paths (operator-supplied); `"TBD"`/`null` where no artifact was supplied. |
| `asset_ids` | object | `model_bundle`, `dataset_manifest`, `class_map` identifiers or checksums. |
| `modality` | enum / null | `AUDIO`, `MOTION`, `VISION` or `FUSION`; `null` means no run. |
| `sample_count` | integer / null | Number of latency samples measured by the operator. |
| `latency_ms` | object | `mean_ms`, `p95_ms`, `max_ms` (number/`null`) and `raw_samples_ms` (array; `[]` when unmeasured). p95 is nearest-rank. |
| `source_label` | string / null | Label identifying the source run, command and operator. |
| `captured_at` | string / null | ISO-8601 date-time with explicit offset or `Z`. |

`"TBD"`, `null` and `[]` are unmeasured states, never results. No repository
file contains measured performance values for a device that was not available.

## Operator procedure

1. Select the target hardware and build with the operator's own SDK and assets.
   This repository does not select hardware, fetch artifacts or provision data.
2. Run the chosen modality on that device and record raw end-to-end inference
   latencies in milliseconds. Compute sample count, mean, nearest-rank p95 and
   max from those raw samples; keep the raw log and the exact command.
3. Copy `benchmark.template.json` to an operator-owned results location and
   fill **every** field with values from that run. Leave `null`, `"TBD"` or
   `[]` where nothing was measured; never estimate or backfill a value.
4. Parse the JSON and call `validateBenchmarkRecord(record)`. Any error, or any
   field still `TBD`, means the record is not review-ready; do not publish a
   device result from it.
5. Call `formatBenchmarkReport(record, validation)`. The report separates
   `SUPPLIED FIELDS` from `TBD / UNMEASURED FIELDS` and states that no benchmark
   was run by this repository. Compare against a budget only if the operator
   supplies one; the existing `BenchmarkFormats` helpers do not assert a verdict
   without such a budget.
6. Archive the record beside the raw log, command, manifest and checksums.
   Provenance missing from the record means `TBD / unmeasured`, even if a
   number appears in a log.

When an operator supplies an Android SDK/Gradle toolchain, the JUnit tests can
be run with `./gradlew :testing:testDebugUnitTest`. No Gradle distribution was
available in this checkout, so the tests were added but not compiled or run.
