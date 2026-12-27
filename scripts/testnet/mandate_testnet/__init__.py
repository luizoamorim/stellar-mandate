"""Mandate TASK-007 Testnet infrastructure (phase 1).

Standard-library only. Nothing in this package generates keys, funds
accounts or submits transactions unless a network-writing pipeline step is
explicitly unlocked (see pipeline.WriteGuard). Phase 1 ships with every
network-writing step locked.
"""

__version__ = "0.1.0"
PRODUCER = "mt7/" + __version__
