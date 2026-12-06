#!/usr/bin/env python3
"""Debug script to trace temporal fusion behavior with 4 sequential samples."""

from modules.fusion import FusionSession, ModalityScore, EMERGENCY, NORMAL
from modules.modality_types import FUSION

PERSISTENCE_CONFIG = {
    'fusion': {
        'weights': {'AUDIO': 0.5, 'MOTION': 0.5, 'VISION': 0.0},
        'threshold': 0.70,
        'min_confidence': 0.30,
        'require_two_modalities': True,
        'temporal': {'ema_alpha': 1.0, 'confirmation_ms': 1500, 'max_gap_ms': 500},
        'stage2': {
            'tau_pre_min': 0.0,
            'lux_min': 0.0,
            'proximity_required': False,
        },
    }
}

session = FusionSession(PERSISTENCE_CONFIG)

# Feed 3 samples at 0, 500, 1000ms with high_pair scores (0.90 each)
print('=== Feeding 3 samples at 0, 500, 1000ms with high_pair scores ===')
for i, ts in enumerate([0.0, 0.5, 1.0], 1):
    scores = [ModalityScore(0.90, 0.90, FUSION, ts, 'AUDIO'), 
              ModalityScore(0.90, 0.90, FUSION, ts, 'MOTION')]
    result = session.decide(scores, ts * 1000)
    print(f'Sample {i} at t={ts*1000}ms: alert={result["alert"]}, ema={result["gate"]["ema_score"]}, reason={result["gate"]["gate_reason"]}, streak={result["gate"]["streak_ms"]}')

# Now decide at 1500ms with subthreshold scores (0.50 each)
print('\n=== Deciding at 1500ms with subthreshold scores ===')
gap_scores = [ModalityScore(0.50, 0.90, FUSION, 1.5, 'AUDIO'), 
              ModalityScore(0.50, 0.90, FUSION, 1.5, 'MOTION')]
subthreshold = session.decide(gap_scores, 1.5 * 1000)
print(f'After gap: alert={subthreshold["alert"]}, ema={subthreshold["gate"]["ema_score"]}, reason={subthreshold["gate"]["gate_reason"]}, streak={subthreshold["gate"]["streak_ms"]}')

# Now feed 4 more samples at 2000, 2500, 3000, 3600ms with subthreshold scores
print('\n=== Feeding 4 more samples at 2000, 2500, 3000, 3600ms with subthreshold scores ===')
for i, ts in enumerate([2.0, 2.5, 3.0, 3.6], 1):
    scores = [ModalityScore(0.50, 0.90, FUSION, ts, 'AUDIO'), 
              ModalityScore(0.50, 0.90, FUSION, ts, 'MOTION')]
    result = session.decide(scores, ts * 1000)
    print(f'Sample {i} at t={ts*1000}ms: alert={result["alert"]}, ema={result["gate"]["ema_score"]}, reason={result["gate"]["gate_reason"]}, streak={result["gate"]["streak_ms"]}')
