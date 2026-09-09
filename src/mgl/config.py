"""Central configuration for the Memory Governance Layer.

All tunables here correspond directly to the parameters defined in the
project report's Temporal Risk Score formula:

    R(m,t) = w1*S(m,t) + w2*A(m,t) + w3*F(m,t) + w4*D(m,t) + w5*X(m,t)

Reference values (recency/exposure half-lives, drift similarity threshold,
baseline weights) are seeded from the report and overridable via env vars.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

from dotenv import load_dotenv

load_dotenv()


def _f(name: str, default: float) -> float:
    val = os.getenv(name)
    return float(val) if val not in (None, "") else default


@dataclass
class Settings:
    # Storage
    chroma_dir: str = os.getenv("MGL_CHROMA_DIR", "./data/chroma")
    sqlite_path: str = os.getenv("MGL_SQLITE_PATH", "./data/mgl.sqlite3")

    # LLM (optional — falls back to rule-based logic when unset)
    anthropic_api_key: str | None = os.getenv("ANTHROPIC_API_KEY") or None
    openai_api_key: str | None = os.getenv("OPENAI_API_KEY") or None

    # Encryption
    encryption_key_b64: str | None = os.getenv("MGL_ENCRYPTION_KEY") or None

    # Embeddings
    embedding_model: str = os.getenv("MGL_EMBEDDING_MODEL", "all-MiniLM-L6-v2")

    # spaCy model (small model by default so the MVP installs fast;
    # swap for en_core_web_trf for report-parity accuracy)
    spacy_model: str = os.getenv("MGL_SPACY_MODEL", "en_core_web_sm")

    # Risk decision threshold (tau in the report).
    # NB: with the baseline weights below, w1+w2 = 0.46 is the ceiling a
    # brand-new isolated record can reach (drift/frequency/exposure start
    # at 0) - so tau must sit below that or write-time gating never fires
    # even for maximally sensitive content. 0.32 is calibrated so routine
    # business content (S0~0.25-0.3) stays under and clearly sensitive
    # content (S0>=0.6) crosses.
    risk_threshold: float = _f("MGL_RISK_THRESHOLD", 0.32)

    # TRS weights (w1..w5), must sum to 1.0
    w_sensitivity: float = _f("MGL_W_SENSITIVITY", 0.34)
    w_recency: float = _f("MGL_W_RECENCY", 0.12)
    w_frequency: float = _f("MGL_W_FREQUENCY", 0.12)
    w_drift: float = _f("MGL_W_DRIFT", 0.24)
    w_exposure: float = _f("MGL_W_EXPOSURE", 0.18)

    # Recency decay half-life (days) -> lambda = ln(2) / half_life
    recency_half_life_days: float = _f("MGL_RECENCY_HALF_LIFE_DAYS", 30)
    # Cross-boundary exposure decay half-life (days)
    exposure_half_life_days: float = _f("MGL_EXPOSURE_HALF_LIFE_DAYS", 180)

    # Drift: cosine-similarity threshold for "linked" records (theta).
    # The report's reference value (0.72) is tuned for larger encoders
    # (mpnet/bge). The MVP's default embedding model (all-MiniLM-L6-v2)
    # produces a lower absolute similarity range - empirically ~0.33 for
    # unrelated sentences vs ~0.45+ for genuinely topically linked ones -
    # so theta is recalibrated down accordingly. Raise back toward 0.72
    # if MGL_EMBEDDING_MODEL is switched to a larger encoder.
    drift_sim_threshold: float = _f("MGL_DRIFT_SIM_THRESHOLD", 0.45)
    # Drift: mean-vs-max-link blend factor (delta)
    drift_blend_delta: float = _f("MGL_DRIFT_BLEND_DELTA", 0.4)

    # Cross-boundary severity weights by boundary type
    exposure_beta: dict = field(
        default_factory=lambda: {"tenant": 1.0, "role": 0.5, "purpose": 0.25}
    )

    # How many nearest neighbours to inspect for drift / exposure checks
    drift_top_k: int = int(os.getenv("MGL_DRIFT_TOP_K", "10"))

    def weights_sum_ok(self, tol: float = 1e-6) -> bool:
        total = (
            self.w_sensitivity
            + self.w_recency
            + self.w_frequency
            + self.w_drift
            + self.w_exposure
        )
        return abs(total - 1.0) <= tol


settings = Settings()
