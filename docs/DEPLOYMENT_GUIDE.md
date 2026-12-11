# Deployment Guide — Human BlackBox v2

**Status: configuration template. Nothing here has been deployed, built or
verified.** This checkout contains no-download Gradle wrapper shims and local
tool scripts, but no wrapper JAR/Gradle distribution, no Android SDK path, no
`google-services.json`, no Firebase project, no trained models, no Dockerfiles,
no Kubernetes manifests and no credentials. The Java on `PATH` is 27.0.1.1,
outside the JDK 17–21 range supported by the pinned AGP 8.5.2 / Gradle 8.7 /
Kotlin 2.0.20 toolchain, so nothing can be built here yet. Firebase
configuration, **any Firebase database (Firestore or Realtime Database)
setup**, dataset provisioning, target hardware and device benchmarks are out of
scope here: no database instructions are supplied. Do not treat any placeholder
below as a working configuration or as evidence of a running system.

> **Assistive tool only — not authoritative emergency detection.** No automatic
> emergency calls are implemented. Any future calling/PSAP integration requires
> explicit configuration, user confirmation and legal review before use.

## 1. Required user-supplied inputs

| Input | Where it belongs | Current state |
|---|---|---|
| Android SDK location (`ANDROID_HOME`, `ANDROID_SDK_ROOT`, machine-local `sdk.dir` in `local.properties`), platform 34 and `adb` | build environment | absent |
| JDK 17 (or 21) as build JVM via `JAVA_HOME` | build environment | blocked: Java 27 on `PATH` is unsupported |
| Installed Gradle 8.7 (`GRADLE_BIN`; `GRADLE_HOME` on Windows) and optional locally generated wrapper JAR | environment / repository root | shims and metadata present; toolchain and JAR absent |
| Firebase project credentials (`app/google-services.json`, project ID, keys, FCM/Auth/Storage configuration) | operator-owned cloud environment | absent; out of scope, no setup instructions here |
| Firebase database (Firestore / Realtime Database) schema, rules and retention | operator-owned cloud environment | explicitly out of scope; no database instructions here |
| Dataset manifests with `license`, `provenance`, `train`/`val`/`test` splits | operator-supplied paths | absent |
| Trained/quantized TFLite artifacts and class map | model bundle path in app assets | absent |
| Target device(s), OS version and measurement hardware | evaluation environment | absent |
| Consent/privacy notice text and legal review | app UI and release process | unresolved |

Secrets must be injected by the operator's secret manager at build/runtime. Never
commit API keys, service-account JSON, keystore files or signed APKs. Exact
SDK/Gradle/JAR, model-asset and target-hardware provisioning plus the real build
and device-benchmark commands are in
[`OPERATOR_PROVISIONING.md`](./OPERATOR_PROVISIONING.md); none of those inputs is
present here and no Firebase dataset instructions are included.

## 2. Android app configuration (placeholders only)

`:app` targets SDK 34, minSdk 29, application ID `com.humanblackbox.humanblackbox.v2`.
Firebase is applied conditionally when `app/google-services.json` exists. The
root build declares the Google Services plugin; the Gradle plugin set must be
verified against a real Gradle/SDK installation before building. The
repositories in `settings.gradle.kts` are unfiltered so AGP, Kotlin and
AndroidX resolve normally.

Illustrative placeholders, not values from this repository:

```text
ANDROID_HOME=<operator-supplied SDK path>
```

No Firebase project, credential or database values are supplied here.
`FirestoreAlertGateway` currently sends only event type, confidence, timestamp,
coarse location string, device status and recommended action to `alerts`; it
subscribes to the `alerts` FCM topic. There is no call path from the app stub to
this gateway yet. `ConsentedEvidenceUploader` refuses to upload unless its
`hasConsent` predicate is true; the app must source that predicate from
`PrivacySettings.evidenceUploadConsent()` (default `false`).

## 3. Firebase / database boundary (out of scope — no setup instructions)

Firebase configuration is not part of this checkout and is not described here.
In particular, **no Firebase database (Firestore or Realtime Database) setup,
collection/schema, rules or retention policy is provided**; no console or CLI
steps should be inferred from the skeleton. The `:cloud` code contains a
`FirestoreAlertGateway` stub and a consent-gated evidence uploader, but no call
path from the app stub and no verified configuration.

If an operator separately enables a cloud path in their own environment, these
are design constraints to preserve, not results or setup instructions:

- Default alert payloads are minimal metadata only (event type, confidence,
  timestamp, coarse location, device status, recommended action); no raw
  audio, video or IMU samples are sent.
- Evidence upload is refused unless the caller's `hasConsent` predicate is
  true; the app must source it from `PrivacySettings.evidenceUploadConsent()`
  (default `false`). No raw media upload is claimed anywhere in this checkout.
- Any emergency-call or PSAP integration would require explicit configuration,
  user confirmation and legal review; none is implemented or authorized.

## 4. Cloud-only components (planned, not present)

No Docker or Kubernetes files exist in this checkout. The intended deployment
boundary is:

```text
[Android device] --FCM/HTTPS(minimal metadata)--> [cloud alert receiver]
                          \--consent-gated encrypted upload--> [object storage]
[Docker image: alert receiver / topic fan-out]   [K8s: Deployment + Service]
[Secrets: FCM server key, Firebase service account] via external secret store
```

Placeholders to be authored by the operator when the cloud scope is implemented:
`Dockerfile` for a minimal alert receiver, a Kubernetes `Deployment`, `Service`,
`ConfigMap` and `Secret` references, network policy restricting egress, and
log-redaction rules. No image is built here and no service endpoint is known.
Firebase itself is a managed service and is not deployed as a container.

## 5. Privacy defaults to preserve

- Per-modality kill switches in `PrivacySettings` currently default to enabled;
  the UI must show and honor them before capture begins.
- Evidence-upload consent defaults to `false` and must remain false on update.
- Rolling evidence window is 60 s; `:data` uses Keystore-backed AES-256-GCM
  encrypted files. The Python baseline uses a documented stand-in and is not
  equivalent; do not claim production AEAD for both paths.
- Local alerts and countdown must work fully offline; cloud delivery is best-effort.
- Visible recording indicator and revocable consent are required before capture.
- Minimal metadata only in default alerts; raw evidence never leaves the device
  without explicit consent.

## 6. Release gates (all currently blocked)

1. JDK 17 or 21 verified (not Java 27), installed Gradle/SDK available and all
   12 modules compile and pass unit tests.
2. Model artifacts, class map and manifest licenses supplied and verified.
3. Fusion tensor contract reconciled (see [`MODEL_CARDS.md`](./MODEL_CARDS.md)).
4. Any operator-side cloud capability is configured outside this checkout;
   Firebase database setup is out of scope and no such instructions are given.
5. Consent UI, manual SOS wiring and local alert path implemented and tested.
6. On-device evaluation completed per [`EVALUATION_PLAN.md`](./EVALUATION_PLAN.md).
7. Legal/privacy review of alert wording and any emergency-call integration.
