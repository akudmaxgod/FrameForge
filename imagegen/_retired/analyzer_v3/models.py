"""Data models and intermediate representations for Story Analyzer V3."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Set, Tuple








from imagegen.shared_nlp.models import (
    DocumentMode,
    EntityModalityV3,
    CoreferenceStatus,
    SyntacticRole,
    EntityType,
    PresenceRole,
    VisualPolicy,
    CoreferenceReasonCode,
    SourceSpan,
    MentionIR,
    EntityIR,
    EventEntityPresenceIR,
    FactIR,
    EventIR,
    SectionIR,
    CoreferenceDecision,
    VisualBeat,
    DocumentIR,
)


class AnalysisOutcome(str, Enum):
    SUCCESS = "success"
    SUCCESS_WITH_WARNINGS = "success_with_warnings"
    PARTIAL_SUCCESS = "partial_success"
    BLOCKED = "blocked"
    INFRASTRUCTURE_FAILED = "infrastructure_failed"














@dataclass
class DocumentModeDecision:
    mode: DocumentMode
    confidence: float
    evidence: List[SourceSpan] = field(default_factory=list)
    section_modes: Dict[str, DocumentMode] = field(default_factory=dict)
    rationale: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "mode": self.mode.value,
            "confidence": self.confidence,
            "evidence": [s.to_dict() for s in self.evidence],
            "section_modes": {k: v.value for k, v in self.section_modes.items()},
            "rationale": self.rationale,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> DocumentModeDecision:
        return cls(
            mode=DocumentMode(data.get("mode", "narrative")),
            confidence=float(data.get("confidence", 1.0)),
            evidence=[SourceSpan.from_dict(s) for s in data.get("evidence", [])],
            section_modes={k: DocumentMode(v) for k, v in data.get("section_modes", {}).items()},
            rationale=str(data.get("rationale", "")),
        )
