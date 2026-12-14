"""Stateful orchestration of accepted models and Java verification stages."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import io
import time
from threading import Lock
from zipfile import ZipFile, ZIP_DEFLATED
from typing import Protocol
from uuid import uuid4

from analyst import AnalysisResult, AnalystAgent
from analyst.corrections import Correction, propose_correction
from java_runner import JavaArtifact, JavaCheckResult, JavaCheckStatus, run_java_module
from java_runner.identity import fingerprint_artifact, fingerprint_model
from model_checker import BehavioralModel, TLCConfig, VerificationStatus, generate_tla

from .schemas import CaseAcceptance, CaseAnalysis, JavaAttempt, JavaReview, PipelineReport, ReviewSeverity


class PipelineError(ValueError):
    """A pipeline operation is not valid for the current case state."""


class CaseNotFoundError(PipelineError):
    """The requested case does not exist in this process."""


class ArtifactGenerator(Protocol):
    def generate(
        self,
        requirements: str,
        model: BehavioralModel,
        model_fingerprint: str,
    ) -> JavaArtifact: ...


class Reviewer(Protocol):
    def review(
        self,
        requirements: str,
        model: BehavioralModel,
        artifact: JavaArtifact,
        model_fingerprint: str,
    ) -> JavaReview: ...


class UnavailableGenerator:
    def generate(self, requirements: str, model: BehavioralModel, model_fingerprint: str) -> JavaArtifact:
        raise PipelineError("Генератор Java не настроен")


class UnavailableReviewer:
    def review(
        self,
        requirements: str,
        model: BehavioralModel,
        artifact: JavaArtifact,
        model_fingerprint: str,
    ) -> JavaReview:
        raise PipelineError("Reviewer Java не настроен")


@dataclass
class CaseState:
    case_id: str
    requirements: str
    model: BehavioralModel
    analysis: AnalysisResult
    model_fingerprint: str
    accepted: bool = False
    artifact: JavaArtifact | None = None
    review: JavaReview | None = None
    check: JavaCheckResult | None = None
    status: str = "ANALYZED"
    message: str | None = None
    attempts: list[JavaAttempt] = field(default_factory=list)
    revoked: bool = False
    created_at: float = field(default_factory=time.monotonic)
    lock: object = field(default_factory=Lock, repr=False)


@dataclass
class CasePipeline:
    agent: AnalystAgent
    generator: ArtifactGenerator = field(default_factory=UnavailableGenerator)
    reviewer: Reviewer = field(default_factory=UnavailableReviewer)
    runner: object = run_java_module
    cases: dict[str, CaseState] = field(default_factory=dict)
    ttl_seconds: float = 3600
    max_cases: int = 64
    store_lock: object = field(default_factory=Lock, repr=False)
    source_mode: str = "live"
    max_attempts: int = 3

    def __post_init__(self):
        if type(self.max_attempts) is not int or not 1 <= self.max_attempts <= 3:
            raise ValueError("Число проходов Java должно быть от 1 до 3")
        if self.source_mode == "recorded" or not callable(getattr(self.generator, "revise", None)):
            self.max_attempts = 1

    def _prune(self):
        now = time.monotonic()
        for identifier, case in list(self.cases.items()):
            if now - case.created_at >= self.ttl_seconds and not case.lock.locked():
                del self.cases[identifier]

    def analyze(self, requirements: str) -> CaseAnalysis:
        with self.store_lock:
            self._prune()
            if len(self.cases) >= self.max_cases:
                raise PipelineError("Хранилище кейсов заполнено; удалите старый кейс")
        analysis = self.agent.analyze(requirements)
        case_id = uuid4().hex
        model_fingerprint = fingerprint_model(analysis.behavioral_model)
        with self.store_lock:
            self._prune()
            if len(self.cases) >= self.max_cases:
                raise PipelineError("Хранилище кейсов заполнено")
            self.cases[case_id] = CaseState(case_id, requirements, analysis.behavioral_model,
                                            analysis, model_fingerprint)
        return CaseAnalysis(case_id=case_id, model_fingerprint=model_fingerprint, analysis=analysis.model_copy(deep=True), mode=self.source_mode)

    def _case(self, case_id: str) -> CaseState:
        with self.store_lock:
            self._prune()
            try:
                return self.cases[case_id]
            except KeyError as error:
                raise CaseNotFoundError("Кейс не найден или срок его хранения истёк") from error

    def suggest(self, case_id: str) -> Correction:
        case = self._case(case_id)
        if case.analysis.verification_result.status != VerificationStatus.PROPERTY_VIOLATED:
            raise PipelineError("Правку можно запросить только при нарушении свойства")
        if self.source_mode == "recorded":
            raise PipelineError("В режиме записи можно уточнить требования вручную")
        return propose_correction(self.agent.provider, case.analysis)

    def specifications(self, case_id: str) -> list[dict[str, str]]:
        model = self._case(case_id).model
        limit = TLCConfig.from_env().max_states
        modules = []
        for prop in model.properties:
            single = model.model_copy(update={"properties": [prop], "interpretation": None})
            files = generate_tla(single, max_states=limit)
            modules.append({"property": prop.name, "tla": files.tla, "cfg": files.cfg})
        return modules

    def accept(self, acceptance: CaseAcceptance) -> CaseAnalysis:
        case = self._case(acceptance.case_id)
        if not acceptance.accepted:
            raise PipelineError("Необходимо явное accepted=true")
        if acceptance.model_fingerprint != case.model_fingerprint or fingerprint_model(case.model) != case.model_fingerprint:
            raise PipelineError("Версия модели не совпадает с сохранённым анализом")
        verification = case.analysis.verification_result
        if verification.status != VerificationStatus.PROPERTY_HOLDS or any(item.status != VerificationStatus.PROPERTY_HOLDS for item in verification.property_results):
            raise PipelineError("Генерация разрешена только после успешной проверки всех свойств")
        case.accepted = True
        if case.status == "ANALYZED":
            case.status = "ACCEPTED"
        return CaseAnalysis(
            case_id=case.case_id,
            model_fingerprint=case.model_fingerprint,
            analysis=case.analysis.model_copy(deep=True),
            accepted=True,
            mode=self.source_mode,
        )

    def generate(self, case_id: str) -> PipelineReport:
        case = self._case(case_id)
        if not case.accepted:
            raise PipelineError("Сначала явно примите модель после успешной проверки")
        if fingerprint_model(case.model) != case.model_fingerprint:
            case.accepted = False
            raise PipelineError("Модель изменилась; необходим новый анализ и принятие")
        if not case.lock.acquire(blocking=False):
            raise PipelineError("Генерация этого кейса уже выполняется")
        case.attempts = []
        previous = None
        try:
            for number in range(1, self.max_attempts + 1):
                case.artifact = case.review = case.check = None
                case.status, case.message = "GENERATING", None
                if case.revoked or fingerprint_model(case.model) != case.model_fingerprint:
                    raise PipelineError("Принятие отозвано или модель изменилась")
                if previous is None:
                    artifact = self.generator.generate(case.requirements, case.model, case.model_fingerprint)
                else:
                    artifact = self.generator.revise(
                        case.requirements, case.model, case.model_fingerprint,
                        previous, case.attempts[-1].feedback,
                    )
                status = self._check_attempt(case, artifact)
                feedback = self._feedback(case, status)
                self._record(case, status, feedback)
                if status == "READY":
                    return self._report(case, status, feedback)
                repairable = status == "REVIEW_REJECTED" or (
                    case.check and case.check.status in {JavaCheckStatus.COMPILE_ERROR, JavaCheckStatus.BEHAVIOR_VIOLATED}
                )
                if not repairable:
                    return self._report(case, status, "Проверка Java не завершена. Автоповтор отключён для этой ошибки.")
                if number == self.max_attempts:
                    return self._report(case, status, f"Достигнут предел проходов ({number}). Код не принят.")
                previous = case.artifact
        except Exception:
            message = "Этап Java не завершён. Проверьте настройки и соответствие версий."
            if not case.revoked:
                self._record(case, "PIPELINE_ERROR", message)
            return self._report(case, "PIPELINE_ERROR", message)
        finally:
            case.lock.release()

    @staticmethod
    def _feedback(case: CaseState, status: str) -> str:
        if status == "READY":
            return "Java-модуль прошёл независимое ревью и поведенческую проверку."
        if status == "REVIEW_REJECTED":
            lines = []
            for item in case.review.findings:
                where = " ".join(str(x) for x in (item.file, item.line, item.transition, item.rule) if x)
                lines.append(f"{item.severity.value} {where}: {item.message}")
            lines.append(case.review.message or "Рецензент отклонил исходники. Сверьте их с моделью.")
        else:
            check = case.check
            lines = [check.status.value, check.failed_check, check.message]
            if check.status == JavaCheckStatus.COMPILE_ERROR:
                lines.append(check.stderr)
            elif check.status == JavaCheckStatus.BEHAVIOR_VIOLATED:
                lines.append(check.stdout[-1500:])
        return "\n".join(line for line in lines if line)[:6000]

    @staticmethod
    def _record(case: CaseState, status: str, feedback: str):
        case.attempts.append(JavaAttempt(
            number=len(case.attempts) + 1, status=status, feedback=feedback,
            generator_model=case.artifact.generator_model if case.artifact else None,
            reviewer_model=case.review.reviewer_model if case.review else None,
            artifact_fingerprint=fingerprint_artifact(case.artifact) if case.artifact else None,
            checks_run=case.check.checks_run if case.check else 0,
        ))

    def _check_attempt(self, case: CaseState, artifact: JavaArtifact) -> str:
        if case.revoked:
            raise PipelineError("Принятие отозвано")
        artifact = JavaArtifact.model_validate(artifact).model_copy(deep=True)
        artifact_fingerprint = fingerprint_artifact(artifact)
        if artifact.model_fingerprint != case.model_fingerprint:
            raise PipelineError("Артефакт ссылается на другую версию модели")
        if fingerprint_model(case.model) != case.model_fingerprint:
            raise PipelineError("Модель изменилась во время генерации")
        case.artifact = artifact
        case.status = "GENERATED"
        review = JavaReview.model_validate(
            self.reviewer.review(
                case.requirements,
                case.model,
                artifact,
                case.model_fingerprint,
            )
        )
        if (
            review.model_fingerprint != case.model_fingerprint
            or review.artifact_fingerprint != artifact_fingerprint
        ):
            raise PipelineError("Результат reviewer относится к другой модели или артефакту")
        if fingerprint_artifact(artifact) != artifact_fingerprint or fingerprint_model(case.model) != case.model_fingerprint:
            raise PipelineError("Модель или исходники изменились во время ревью")
        case.review = review
        if case.revoked:
            raise PipelineError("Принятие отозвано")
        if not artifact.generator_model or not review.reviewer_model or artifact.generator_model.casefold() == review.reviewer_model.casefold():
            raise PipelineError("Нужны две разные подтверждённые модели LLM")
        paths = {source.path: len(source.content.splitlines()) for source in artifact.files}
        for finding in review.findings:
            if finding.file is not None and (finding.file not in paths or (finding.line is not None and finding.line > paths[finding.file])):
                raise PipelineError("Reviewer указал несуществующий файл/строку")
        if not review.approved or any(item.severity == ReviewSeverity.ERROR for item in review.findings):
            return "REVIEW_REJECTED"
        case.status = "REVIEWED"
        check = self.runner(artifact, case.model)
        case.check = JavaCheckResult.model_validate(check)
        if case.check.model_fingerprint != case.model_fingerprint or case.check.artifact_fingerprint != artifact_fingerprint:
            raise PipelineError("Проверка Java относится к другой модели или исходникам")
        if case.revoked:
            raise PipelineError("Принятие отозвано")
        if fingerprint_model(case.model) != case.model_fingerprint or fingerprint_artifact(artifact) != artifact_fingerprint:
            raise PipelineError("Модель или исходники изменились во время проверки")
        if case.check.status != JavaCheckStatus.PASSED:
            return "JAVA_CHECK_FAILED"
        if case.check.compilation != "PASSED" or case.check.coverage != "COMPLETE_STATE_EVENT":
            raise PipelineError("Недостаточно свидетельств компиляции и покрытия")
        return "READY"

    def _report(self, case: CaseState, status: str, message: str | None, *, persist: bool = True) -> PipelineReport:
        if case.revoked:
            case.artifact = case.review = case.check = None
            case.attempts = []
            status, message = "PIPELINE_ERROR", "Кейс удалён, принятие отозвано"
        if persist:
            case.status, case.message = status, message
        return PipelineReport(
            case_id=case.case_id,
            status=status,
            model_fingerprint=case.model_fingerprint,
            artifact=case.artifact.model_copy(deep=True) if case.artifact else None,
            artifact_fingerprint=fingerprint_artifact(case.artifact) if case.artifact else None,
            review=case.review.model_copy(deep=True) if case.review else None,
            compile_and_check=case.check.model_copy(deep=True) if case.check else None,
            message=message,
            attempts=list(case.attempts), max_attempts=self.max_attempts,
            mode=self.source_mode,
        )

    def report(self, case_id: str) -> PipelineReport:
        case = self._case(case_id)
        # Не выводим READY из старого check после ошибки нового запуска.
        return self._report(case, case.status, case.message, persist=False)

    def delete(self, case_id: str):
        case = self._case(case_id)
        # Отзыв действует и во время внешнего вызова: его ответ уже не даст READY.
        with self.store_lock:
            case.revoked, case.accepted = True, False
            self.cases.pop(case_id, None)

    def download(self, case_id: str) -> bytes:
        case = self._case(case_id)
        if not case.lock.acquire(blocking=False):
            raise PipelineError("Дождитесь окончания генерации")
        try:
            if case.artifact is None:
                raise PipelineError("Исходники ещё не сгенерированы")
            buffer = io.BytesIO()
            with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
                for source in case.artifact.files:
                    archive.writestr("sources/" + source.path, source.content)
                archive.writestr("report.json", self.report(case_id).model_dump_json(indent=2))
                archive.writestr("model.json", case.model.model_dump_json(indent=2))
                archive.writestr("README.txt", "Сгенерированный Java-модуль. Статус и отпечатки — report.json.\n"
                                 "LLM-ревью и тесты не доказывают эквивалентность Java.\n"
                                 + (getattr(case.artifact, "instruction", None) or ""))
            return buffer.getvalue()
        finally:
            case.lock.release()
