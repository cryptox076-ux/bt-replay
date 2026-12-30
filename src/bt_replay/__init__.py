"""bt-replay: Deterministic record/replay regression testing for Bittensor validator scoring."""

from bt_replay.adversarial import (
    AdversarialCase,
    AdversarialOutcome,
    AdversarialSuiteResult,
    generate_adversarial_fixtures,
    run_adversarial_suite,
)
from bt_replay.diff import DriftBudget, DriftMetrics, DriftReport, compare_runs
from bt_replay.runner import ReplayRunner, RunResult, assert_valid_weights, quantize_u16
from bt_replay.schema import (
    SCHEMA_VERSION,
    MetagraphSnapshot,
    MinerResponse,
    NeuronRecord,
    Provenance,
    ReplayFixture,
    load_fixture,
    save_fixture,
)

__version__ = "0.1.0"

__all__ = [
    "SCHEMA_VERSION",
    "__version__",
    "AdversarialCase",
    "AdversarialOutcome",
    "AdversarialSuiteResult",
    "DriftBudget",
    "DriftMetrics",
    "DriftReport",
    "MetagraphSnapshot",
    "MinerResponse",
    "NeuronRecord",
    "Provenance",
    "ReplayFixture",
    "ReplayRunner",
    "RunResult",
    "assert_valid_weights",
    "compare_runs",
    "generate_adversarial_fixtures",
    "load_fixture",
    "quantize_u16",
    "run_adversarial_suite",
    "save_fixture",
]
