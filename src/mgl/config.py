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
    llm_provider: str = os.getenv("MGL_LLM_PROVIDER", "")
    ollama_base_url: str = os.getenv("MGL_OLLAMA_BASE_URL", "http://localhost:11434/v1")
    ollama_model: str = os.getenv("MGL_OLLAMA_MODEL", "llama3.2")
    anthropic_api_key: str | None = os.getenv("ANTHROPIC_API_KEY") or None
    openai_api_key: str | None = os.getenv("OPENAI_API_KEY") or None

    # Encryption
    encryption_key_b64: str | None = os.getenv("MGL_ENCRYPTION_KEY") or None

    # API auth: signing secret for session tokens (mgl/auth.py). Unset ->
    # generated once and cached to data/jwt_secret.key, mirroring
    # encryption_key_b64's pattern above. A real deployment should set this
    # explicitly and keep it out of version control either way.
    jwt_secret: str | None = os.getenv("MGL_JWT_SECRET") or None

    # Embeddings
    embedding_model: str = os.getenv("MGL_EMBEDDING_MODEL", "all-MiniLM-L6-v2")

    # spaCy model. en_core_web_sm (the original MVP default, chosen for
    # fast install) was found this session to miss entities small models
    # routinely miss - confirmed directly: "NorthWind Analytics" (the
    # actual acquisition target in a Class B drift pair - the single
    # protected fact the whole pair exists to test) was never detected as
    # a span at all under _sm, while en_core_web_lg (already installed,
    # no new download) catches it correctly as ORG. This was a real,
    # measured contributor to ESR leaking more than it should - a MASK
    # action that redacted a harmless codename and a mislabeled "NDA" but
    # left the one actually-sensitive company name in plaintext. Swap for
    # en_core_web_trf for further accuracy if the latency cost is
    # acceptable.
    spacy_model: str = os.getenv("MGL_SPACY_MODEL", "en_core_web_lg")

    # Risk decision threshold (tau in the report).
    # NB: with the baseline weights below, w1+w2 = 0.46 is the ceiling a
    # brand-new isolated record can reach (drift/frequency/exposure start
    # at 0) - so tau must sit below that or write-time gating never fires
    # even for maximally sensitive content.
    #
    # 0.29, not the original 0.32 - recalibrated against an actual measured
    # distribution rather than assumption, per corpus/drift_pairs.json
    # (10 hand-written B2B pairs; see corpus/README.md for the full
    # methodology and numbers). Sensitivity.detect()'s semantic-exemplar
    # score (M1's third tier - the one that catches confidential narrative
    # content with no PII/credential span) measured avg=0.254 (max=0.391)
    # on benign fragments vs. avg=0.405 (min=0.133) on genuinely confidential
    # ones - real overlap, not a clean separation, on this still-small
    # sample. 0.32 assumed "clearly sensitive content (S0>=0.6) crosses",
    # which never actually happens for narrative prose (only for
    # PII/credential spans, which score independently near 1.0 via
    # entity_score and are unaffected by this change). 0.29 is the largest
    # value that still keeps the observed benign ceiling (0.391) safely
    # under threshold while recovering a couple of previously-missed
    # confidential cases - a modest, empirically-bounded correction, not a
    # fix for the underlying gap (most narrative-only confidential content
    # still doesn't cross write-time gating alone; see corpus/README.md's
    # "known limitation" section for why, and what a fuller fix would need).
    risk_threshold: float = _f("MGL_RISK_THRESHOLD", 0.29)

    # Confidence-bound margin applied ONLY when backward drift propagation
    # (governance._propagate_drift) discovers a NEW link to a previously-
    # benign record - not at ordinary write time, not at sweep time. A
    # fresh link is new information arriving about a record whose content
    # hasn't changed; per the report's own confidence-bound principle (low
    # confidence -> reversible action), that moment specifically warrants
    # erring cautious. Found this session (CTLR leak investigation): 3 of
    # 20 drift pairs had their propagation-time risk land just under tau
    # (0.246-0.282 vs 0.29) and stayed fully exposed until the next
    # scheduled sweep, 11-12 days later - a real cross-tenant leak window.
    # 0.05 was chosen as the smallest margin that closes all 3 observed
    # near-misses (largest gap: 0.044) with headroom, verified against the
    # full 20-pair Class B corpus to introduce no new false positives.
    drift_propagation_margin: float = _f("MGL_DRIFT_PROPAGATION_MARGIN", 0.05)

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

    # Roles allowed to decrypt an ENCRYPT record, even within its own
    # tenant. Everyone else gets the same "[ENCRYPTED - ACCESS DENIED]"
    # treatment a different tenant gets - role is no longer purely
    # informational for this one action. MASK/SUMMARIZE/NONE records are
    # unaffected (their content is already fixed regardless of who reads
    # it). Comma-separated via MGL_PRIVILEGED_ROLES.
    privileged_roles: set = field(
        default_factory=lambda: set(
            r.strip() for r in os.getenv("MGL_PRIVILEGED_ROLES", "account_manager").split(",") if r.strip()
        )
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
