# Datasets and Training Plan (proposal, unverified)

**Read this first.** Nothing in this plan was downloaded or licence-checked by the
project. Sizes are approximate and quoted from the plan's author's memory.
Licences and access rules change, so open each dataset's own page and record the
licence in a dataset manifest before training. A machine-readable copy of this
catalogue lives in `scripts/python/dataset_catalog.py`; every entry there is
deliberately marked `license_verified: false`.

## 1. Reality check

There is no large public dataset of real emergencies recorded on phones with
audio + motion + camera + context together. The realistic way to get "huge" data
is four layers:

1. Large general corpora to pretrain encoders (AudioSet, Ego4D, Capture-24,
   Places365, COCO).
2. Small labelled event datasets to fine-tune (SisFall, KFall, FallAllD, MIVIA,
   UCF-Crime, ...).
3. Large synthetic data you generate (section 4), always labelled SYNTHETIC.
4. Your own consented data, mainly for hard negatives and target phone
   placements.

## 2. Catalogue by modality

Access codes: **Open** = download freely (still check licence); **Request** =
form/agreement needed; **Links** = YouTube-link dataset (check platform terms;
many clips are gone).

### 2.1 Audio (distress, impacts, alarms, background)

| Dataset | Content | Approx size | Use here | Access / note |
|---|---|---|---|---|
| AudioSet | 527 classes incl. screaming, shout, crying, glass, shatter, explosion, gunshot, siren, smoke detector | ~2M clips, ~5,800 h | Main pretrain/fine-tune pool; TV/movie screams as hard negatives | Links; annotations CC BY |
| FSD50K (Freesound) | 200 AudioSet-ontology classes | ~51k clips, ~100 h | Clean, downloadable alternative to AudioSet | Open; per-clip CC, some NC |
| VGGSound | Audio-visual clips, 309 classes | ~200k clips | Audio-visual pairs | Links |
| ESC-50 | 50 everyday sound classes | 2,000 clips | Benchmarks, negatives | Open; CC BY-NC |
| UrbanSound8K | 10 urban classes incl. siren, gun shot | ~8.7k clips | Urban negatives/positives | Open; CC BY-NC |
| MIVIA Audio Events | Glass breaking, gunshots, screams in noisy surveillance audio | ~6k events | Closest to scream detection in noise | Request; research use |
| Mozilla Common Voice | Read speech incl. Arabic | thousands of hours | Speech negatives, keyword spotting, Arabic coverage | Open; CC0 |
| LibriSpeech | English read speech | ~1,000 h | Speech negatives | Open; CC BY |
| MUSAN | Music, speech, noise | ~109 h | Noise/music augmentation | Open |
| RIRS_NOISES (OpenSLR 28) | Room impulse responses + noises | small | Room/reverb augmentation | Open |
| DEMAND, WHAM! noise | Real-environment noise | small | Noise augmentation | Open |
| RAVDESS, CREMA-D | Acted emotional speech | ~1.4k / ~7.4k clips | Weak proxy for vocal distress (acted, not real) | Open; check NC |

**Gap:** real distress audio is scarce, and Arabic distress phrases are almost
absent. Plan to record consented acted samples and use TTS plus augmentation,
labelled SYNTHETIC/ACTED.

### 2.2 Motion / IMU (falls, activity, driving)

| Dataset | Content | Approx size | Use here | Access / note |
|---|---|---|---|---|
| SisFall | 19 ADL + 15 fall types, waist accel, young + elderly | 38 subjects, ~4.5k trials | Core fall training | Open |
| KFall | Falls + ADL, low-back IMU (accel+gyro), 100 Hz | 32 subjects, ~5k trials | Cross-dataset testing | Open |
| FallAllD | Falls + ADL, waist/wrist/neck, barometer | 15 subjects, ~26k files | Multi-placement; barometer cue | Open (verify counts) |
| UniMiB SHAR | Smartphone in pocket, 9 ADL + 8 fall classes | 30 subjects, ~11.8k samples | Matches phone use | Open |
| MobiAct / MobiFall | Smartphone in pocket, falls + ADL | ~60 subjects | Phone placement | Request |
| UP-Fall | Cameras + wearable IMU + ambient sensors, synchronised | 17 subjects | Real aligned IMU+video | Open |
| UMAFall | Multi-body-position IMUs | ~19 subjects | Placement variety | Open |
| FARSEEING | Real-world falls of older adults | small | Gold-standard realism check | Request |
| Capture-24 (Oxford) | Free-living wrist accelerometer, camera-based labels | ~150 people | Huge negative stream; self-supervised pretrain | Open (verify licence) |
| ExtraSensory | Phone + watch sensors in the wild | 60 users, ~300k labelled minutes | Context + motion + audio-feature realism | Open |
| UAH-DriveSet | Smartphone driving behaviour | 6 drivers | Unsafe-driving signals | Open |
| WISDM, UCI-HAR, PAMAP2, HHAR | Everyday activity IMU | various | Extra ADL negatives | Open |

### 2.3 Vision (pose, falls, violence, fire, scene)

| Dataset | Content | Approx size | Use here | Access / note |
|---|---|---|---|---|
| COCO Keypoints | Human pose | ~200k images | Pose model (use pretrained) | Open |
| NTU RGB+D 120 | Skeleton + video actions incl. falling, punching, kicking | ~114k samples | Skeleton-only temporal head (privacy-friendly) | Request |
| UR Fall Detection | Kinect + accelerometer falls | 70 sequences | Small fall test set | Open |
| Le2i, Multicam Fall | Fall videos | ~190 / ~24 scenes | Fall test sets | Open |
| UCF-Crime | Surveillance anomalies: assault, abuse, arson, explosion, fighting, shooting, road accident | 1,900 videos, ~128 h | Violence/accident cues | Open (research) |
| XD-Violence | Audio + video: abuse, car accident, explosion, fighting, riot, shooting | ~4.7k videos, ~217 h | Real multimodal (A+V) fusion | Open (verify) |
| RWF-2000, Hockey Fight | Fight clips | 2,000 / 1,000 clips | Violence | Request / Open |
| D-Fire, FASDD | Fire and smoke images (YOLO format) | ~21k / ~100k+ | Fire/smoke head | Open (verify licence) |
| Places365 | Scene categories | ~1.8M images | Scene context | Open |
| Ego4D | Egocentric video + audio (+IMU subset) | ~3,670 h | Large multimodal pretraining | Request (agreement) |

### 2.4 Context, routine and places

| Dataset | Content | Approx size | Use here | Access / note |
|---|---|---|---|---|
| GeoLife (Microsoft) | GPS trajectories | 182 users, ~25M points | Routine learning, route deviation | Open |
| StudentLife (Dartmouth) | Phone sensing: activity, audio inference, GPS, light, sleep, surveys | 48 students, 10 weeks | Baseline/anomaly design | Open |
| ExtraSensory | See 2.2 | | Context labels | Open |
| Gowalla / Foursquare check-ins (SNAP) | Place visits | large | Place/time patterns | Open |
| T-Drive | Taxi GPS | ~10k taxis | Vehicle motion patterns | Open |
| OpenStreetMap / Overture Maps | POIs: hospitals, police, pharmacies, venues, lighting | global | Recommendation engine place directory | Open (ODbL attribution) |

**Caution on crime statistics** (city open-data portals): usable only as a
coarse prior and with a fairness review. They encode reporting bias and can
stigmatise neighbourhoods. Do not use them to profile people.

### 2.5 Motion capture for synthetic IMU

| Dataset | Content | Note |
|---|---|---|
| AMASS | ~40 h, 11k+ motions (SMPL) | Registration, research use; virtual-IMU source |
| CMU Mocap | Classic mocap | Open |

## 3. Which data trains which component

| Component | Pretrain / backbone | Fine-tune | Hard negatives / false-alarm testing |
|---|---|---|---|
| Audio head | Pretrained AudioSet model (YAMNet/PANNs/BEATs-style) | FSD50K + AudioSet distress classes + MIVIA | TV/movie screams, Common Voice, MUSAN, UrbanSound8K |
| Motion head | Self-supervised on Capture-24 (+ ExtraSensory) | SisFall + KFall + FallAllD + UniMiB + MobiAct, subject-wise splits | Capture-24, ExtraSensory, own phone logs: report false alarms per day |
| Vision (privacy-first) | Pretrained pose model on COCO | Skeleton temporal head on NTU RGB+D + UR/Le2i/UP-Fall | Everyday video, UCF-Crime normal clips |
| Fire/smoke | Pretrained detector | D-Fire + FASDD | Kitchen steam, sunsets, lights |
| Context + baseline | none needed | ExtraSensory + StudentLife + GeoLife | Synthetic routines with injected deviations |
| Fusion / risk | none | XD-Violence (A+V), UP-Fall (video+IMU) + synthetic aligned scenarios | Day-in-the-life synthetic streams |

Evaluation rules: subject-wise splits, cross-dataset tests (train SisFall, test
KFall/UniMiB), final numbers only on real held-out data. Synthetic data may
train, but never use the same generator for both training and the final test.

## 4. Synthetic data engine

- **Audio:** mix distress/impact/alarm events into background scenes with
  Scaper or a custom mixer; random SNR 0-20 dB, room impulse responses,
  headphone/pocket muffling, TV/phone-speaker colouration (hard negatives),
  SpecAugment. Add TTS Arabic and English "help" phrases (label ACTED).
- **IMU:** generate virtual accelerometer/gyro from AMASS/SMPL motions (and from
  pose in video, IMUTube-style); randomise phone placement (hand, pocket, bag,
  table), orientation, sensor noise, gravity, sampling jitter, dropout. Add
  vehicle vibration/speed-bump patterns and phone-drop events as negatives.
- **Context/routines:** a seeded generator of week-long routines (home/work/
  commute/gym) with injected deviations (off-route, long unexplained stop, night
  + unfamiliar place).
- **Scenarios:** compose eval-harness scenarios (commute, gym, TV scream,
  kitchen, party, real fall + stillness, ...) into aligned multimodal streams.
  An LLM can write scenario scripts; a deterministic generator turns them into
  data.
- Tag everything `SYNTHETIC` in the manifest; report real-vs-synthetic results
  separately.

## 5. Collect your own data (small but decisive)

- Consented volunteers, ethics approval, a recorder app logging IMU + audio
  features + coarse context, with a mark-event button.
- Scripted falls on a mattress (backward/forward/sideways, slow/fast, with and
  without recovery), phone in pocket/hand/bag.
- Two weeks of everyday wear from 5-10 people gives a realistic false-alarm
  stream: the most valuable thing you can collect.
- Never record people without consent. Store raw data encrypted and keep it off
  GitHub.

## 6. Legal and ethics checklist

1. Record each dataset's licence, source and hash in the manifest. Many are
   non-commercial/research-only: fine for a thesis, a problem if you later
   distribute weights commercially.
2. YouTube-link datasets (AudioSet, VGGSound, Kinetics): check platform terms
   before fetching media; prefer downloadable mirrors (FSD50K) where possible.
3. Request-based datasets (NTU RGB+D, FARSEEING, Ego4D, AMASS, MobiAct) need
   signed agreements; do not redistribute them.
4. Human-subject data: consent form, anonymisation, data-retention plan, ethics
   sign-off.
5. Do not train a model to identify individuals. Prefer skeleton-only vision
   over keeping face pixels.
6. Keep claims honest: label acted data ACTED, generated data SYNTHETIC,
   everything unmeasured TBD.

## 7. How this plan plugs into the repository

- `python3 scripts/python/dataset_catalog.py --check` validates the plan
  catalogue (ids, modalities, access, licence flags) without any network use.
- `python3 scripts/python/dataset_catalog.py --modality audio` lists plan rows.
- `python3 scripts/python/dataset_manifest.py OPERATOR_SUPPLIED/manifest.json`
  validates an operator manifest. It now accepts research-only and
  agreement-gated licences but rejects over-claims: a non-commercial licence
  cannot claim commercial use, a research-only or request-only licence cannot
  claim unrestricted redistribution, and `request-only` requires
  `agreement_signed: true`.
- Nothing in these tools downloads data, checks a URL, or asserts that a dataset
  exists as described. `license_verified` stays false until an operator records
  the real licence.
