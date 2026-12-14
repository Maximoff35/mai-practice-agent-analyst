"""Contracts for the accepted-model and Java verification pipeline."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from analyst import AnalysisResult
from java_runner import JavaArtifact, JavaCheckResult


class ReviewSeverity(StrEnum):
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"


class ReviewFinding(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    severity: ReviewSeverity
    message: str = Field(min_length=1, max_length=4_000)
    file: str | None = Field(default=None, min_length=1, max_length=240)
    line: int | None = Field(default=None, ge=1)
    rule: str | None = Field(default=None, min_length=1, max_length=120)
    transition: str | None = Field(default=None, min_length=1, max_length=120)


class JavaReview(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    approved: bool
    findings: list[ReviewFinding] = Field(default_factory=list, max_length=128)
    reviewer_model: str | None = Field(default=None, min_length=1, max_length=160)
    artifact_fingerprint: str = Field(min_length=1, max_length=128)
    model_fingerprint: str = Field(min_length=1, max_length=128)
    message: str | None = Field(default=None, max_length=4_000)


class CaseAnalysis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str
    model_fingerprint: str
    analysis: AnalysisResult
    accepted: bool = False
    mode: Literal["live", "recorded"] = "live"


class CaseAcceptance(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    case_id: str
    model_fingerprint: str
    accepted: bool = True


class JavaAttempt(BaseModel):
    """Краткий протокол одного прохода без копирования исходников и логов."""

    number: int
    status: Literal["REVIEW_REJECTED", "JAVA_CHECK_FAILED", "READY", "PIPELINE_ERROR"]
    generator_model: str | None = None
    reviewer_model: str | None = None
    artifact_fingerprint: str | None = None
    feedback: str
    checks_run: int = 0


class PipelineReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str
    status: Literal["ANALYZED", "ACCEPTED", "GENERATING", "GENERATED", "REVIEWED", "READY", "REVIEW_REJECTED", "JAVA_CHECK_FAILED", "PIPELINE_ERROR"]
    model_fingerprint: str
    artifact_fingerprint: str | None = None
    artifact: JavaArtifact | None = None
    attempts: list[JavaAttempt] = Field(default_factory=list)
    max_attempts: int = Field(default=1, ge=1, le=3)
    review: JavaReview | None = None
    compile_and_check: JavaCheckResult | None = None
    message: str | None = None
    mode: Literal["live", "recorded"] = "live"

