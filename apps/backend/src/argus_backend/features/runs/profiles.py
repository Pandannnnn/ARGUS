"""Run profile use cases: create, duplicate, rename, edit, export, import and check.

Operator only. Saving, importing or loading a profile resolves its references and stores
it; it starts no process, starts no run and grants no flight authority. A run started from
a profile (``POST /api/v1/runs`` with ``profile_id``) keeps its own resolved snapshot.

Names are unique. An import is always a new, separate profile with a new ID; when its name
is taken it gets the first free ``"<name> (n)"``, so importing never overwrites anything.
"""

import json
from datetime import UTC, datetime
from typing import Annotated, Any
from uuid import UUID, uuid4

from argus_backend.features.runs.models import RunProfile
from argus_backend.features.runs.profile_schema import (
    DOCUMENT_FORMAT,
    SCHEMA_VERSION,
    ExportProvenance,
    ProfileDocument,
    ProfileName,
    ProfileOrigin,
    ProfileSettings,
    credential_paths,
)
from argus_backend.features.runs.resolution import refuse, resolve_settings
from argus_backend.infrastructure.auth import require_scope
from argus_backend.infrastructure.database import DbSession, lock_for_write
from argus_backend.infrastructure.rejections import ReferenceProblem, RejectionError
from argus_contracts import Principal, RejectionReason, RejectionResult, Scope, Sha256Digest
from fastapi import APIRouter, Body, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select, update
from sqlalchemy.orm import Session

router = APIRouter(prefix="/api/v1/run-profiles", tags=["run profiles"])

ProfileManager = Annotated[Principal, Depends(require_scope(Scope.RUN_MANAGE))]
REFUSALS: dict[int | str, dict[str, Any]] = {
    status: {"model": RejectionResult} for status in (401, 403, 404, 409, 422)
}


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProblemView(_Model):
    path: str
    """Where in the document or settings, e.g. ``slam.configuration_id``."""
    code: str
    """``missing``, ``invalid``, ``unsupported``, ``not_admitted``, ``malformed``,
    ``unsupported_version`` or ``credential``."""
    detail: str


class ProfileView(_Model):
    profile_id: UUID
    name: str
    revision: int
    settings: ProfileSettings
    settings_sha256: Sha256Digest
    origin: ProfileOrigin
    origin_ref: dict[str, Any] | None
    """The source profile revision of a duplicate, or the export provenance of an import."""
    created_at: datetime
    created_by: UUID
    updated_at: datetime
    updated_by: UUID
    problems: list[ProblemView]
    """References that do not resolve on this installation now; empty when it can start a run."""


class CreateProfileRequest(_Model):
    name: ProfileName
    settings: ProfileSettings


class EditProfileRequest(_Model):
    expected_revision: Annotated[int, Field(ge=1)]
    settings: ProfileSettings


class RenameProfileRequest(_Model):
    expected_revision: Annotated[int, Field(ge=1)]
    name: ProfileName


class DuplicateProfileRequest(_Model):
    name: ProfileName | None = None
    """Omitted: ``"<name> (copy)"``, numbered when taken."""


class ProfileCheck(_Model):
    valid: bool
    problems: list[ProblemView]


# --- helpers --------------------------------------------------------------------------------


def _problems(problems: list[ReferenceProblem]) -> list[ProblemView]:
    return [ProblemView(path=p.path, code=p.code, detail=p.detail) for p in problems]


def _resolve(
    session: Session, request: Request, settings: ProfileSettings
) -> list[ReferenceProblem]:
    state = request.app.state
    return resolve_settings(session, settings, state.settings, state.zones).problems


def _view(session: Session, request: Request, profile: RunProfile) -> ProfileView:
    settings = ProfileSettings.model_validate_json(profile.settings_json)
    return ProfileView(
        profile_id=profile.profile_id,
        name=profile.name,
        revision=profile.revision,
        settings=settings,
        settings_sha256=profile.settings_sha256,
        origin=ProfileOrigin(profile.origin),
        origin_ref=json.loads(profile.origin_json) if profile.origin_json else None,
        created_at=profile.created_at,
        created_by=profile.created_by,
        updated_at=profile.updated_at,
        updated_by=profile.updated_by,
        problems=_problems(_resolve(session, request, settings)),
    )


def _existing(session: Session, profile_id: UUID) -> RunProfile:
    profile = session.get(RunProfile, profile_id)
    if profile is None:
        raise RejectionError(
            404, RejectionReason.NOT_FOUND, f"run profile {profile_id} does not exist"
        )
    return profile


def _name_taken(session: Session, name: str, *, besides: UUID | None = None) -> bool:
    query = select(RunProfile.profile_id).where(RunProfile.name == name)
    if besides is not None:
        query = query.where(RunProfile.profile_id != besides)
    return session.scalars(query).first() is not None


def _require_free_name(session: Session, name: str, *, besides: UUID | None = None) -> None:
    if _name_taken(session, name, besides=besides):
        raise RejectionError(409, RejectionReason.DUPLICATE, f"a profile named {name!r} exists")


def _free_name(session: Session, wanted: str) -> str:
    """``wanted``, or the first free ``"<wanted> (n)"`` (the base shortened to fit 100 chars)."""

    if not _name_taken(session, wanted):
        return wanted
    for number in range(2, 10_000):
        suffix = f" ({number})"
        candidate = wanted[: 100 - len(suffix)].rstrip() + suffix
        if not _name_taken(session, candidate):
            return candidate
    raise RejectionError(409, RejectionReason.DUPLICATE, f"no free name for {wanted!r}")


def _require_resolved(
    session: Session, request: Request, settings: ProfileSettings, what: str
) -> None:
    problems = _resolve(session, request, settings)
    if problems:
        raise refuse(problems, what)


def _require_no_credentials(value: dict[str, Any]) -> None:
    found = credential_paths(value)
    if found:
        raise RejectionError(
            422,
            RejectionReason.MALFORMED,
            "a profile never carries credentials; remove: " + ", ".join(found)[:400],
        )


def _insert(
    session: Session,
    *,
    name: str,
    settings: ProfileSettings,
    origin: ProfileOrigin,
    origin_ref: dict[str, Any] | None,
    by: UUID,
) -> RunProfile:
    now = datetime.now(UTC)
    profile = RunProfile(
        profile_id=uuid4(),
        name=name,
        revision=1,
        settings_json=settings.model_dump_json(),
        settings_sha256=settings.digest(),
        origin=origin.value,
        origin_json=json.dumps(origin_ref, sort_keys=True) if origin_ref is not None else None,
        created_at=now,
        created_by=by,
        updated_at=now,
        updated_by=by,
    )
    session.add(profile)
    session.flush()
    return profile


def _apply(
    session: Session, profile: RunProfile, expected_revision: int, values: dict[str, Any], by: UUID
) -> None:
    """Optimistic update: only the revision the operator saw can be changed."""

    if expected_revision != profile.revision:
        raise RejectionError(
            409,
            RejectionReason.STALE_REVISION,
            "the profile changed since it was loaded; reload it",
            expected_revision=expected_revision,
            actual_revision=profile.revision,
        )
    applied = session.execute(
        update(RunProfile)
        .where(
            RunProfile.profile_id == profile.profile_id, RunProfile.revision == expected_revision
        )
        .values(
            revision=expected_revision + 1, updated_at=datetime.now(UTC), updated_by=by, **values
        )
    ).rowcount
    if applied != 1:  # pragma: no cover - the write lock serializes edits
        raise RejectionError(409, RejectionReason.STALE_REVISION, "the profile changed; reload it")
    session.refresh(profile)


def _schema_problems(error: ValidationError) -> list[ReferenceProblem]:
    return [
        ReferenceProblem(".".join(map(str, e["loc"])) or "(document)", "malformed", e["msg"])
        for e in error.errors()
    ]


def parse_document(
    body: Any,
) -> tuple[ProfileDocument | None, list[ReferenceProblem], RejectionReason]:
    """The validated document, or every schema problem with the refusal reason to use."""

    if not isinstance(body, dict) or body.get("format") != DOCUMENT_FORMAT:
        return (
            None,
            [ReferenceProblem("format", "malformed", f"not an {DOCUMENT_FORMAT} document")],
            RejectionReason.MALFORMED,
        )
    if body.get("schema_version") != SCHEMA_VERSION:
        return (
            None,
            [
                ReferenceProblem(
                    "schema_version",
                    "unsupported_version",
                    f"schema_version {body.get('schema_version')!r} is not supported "
                    f"(supported: {SCHEMA_VERSION})",
                )
            ],
            RejectionReason.UNSUPPORTED_VERSION,
        )
    credentials = credential_paths(body)
    if credentials:
        return (
            None,
            [
                ReferenceProblem(path, "credential", "a profile never carries credentials")
                for path in credentials
            ],
            RejectionReason.MALFORMED,
        )
    try:
        return ProfileDocument.model_validate(body), [], RejectionReason.MALFORMED
    except ValidationError as error:
        return None, _schema_problems(error), RejectionReason.MALFORMED


# --- routes ---------------------------------------------------------------------------------


@router.get("", response_model=list[ProfileView], responses=REFUSALS)
def list_profiles(request: Request, session: DbSession, _: ProfileManager) -> list[ProfileView]:
    """Every saved profile by name, with what does not resolve on this installation now."""

    return [
        _view(session, request, profile)
        for profile in session.scalars(select(RunProfile).order_by(RunProfile.name))
    ]


@router.post("", status_code=201, response_model=ProfileView, responses=REFUSALS)
def create_profile(
    body: CreateProfileRequest, request: Request, session: DbSession, operator: ProfileManager
) -> ProfileView:
    _require_no_credentials({"name": body.name})
    _require_resolved(session, request, body.settings, "the profile does not resolve")
    lock_for_write(session)
    _require_free_name(session, body.name)
    profile = _insert(
        session,
        name=body.name,
        settings=body.settings,
        origin=ProfileOrigin.CREATED,
        origin_ref=None,
        by=operator.principal_id,
    )
    return _view(session, request, profile)


@router.post("/import", status_code=201, response_model=ProfileView, responses=REFUSALS)
def import_profile(
    request: Request,
    session: DbSession,
    operator: ProfileManager,
    document: Annotated[Any, Body(description="An exported argus-run-profile document")],
) -> ProfileView:
    """Import as a new, separate profile; every reference must resolve on this installation."""

    parsed, problems, reason = parse_document(document)
    if parsed is None:
        detail = "; ".join(p.describe() for p in problems)
        raise RejectionError(422, reason, detail[:497] + "..." if len(detail) > 500 else detail)
    _require_resolved(session, request, parsed.settings, "the imported profile does not resolve")
    lock_for_write(session)
    profile = _insert(
        session,
        name=_free_name(session, parsed.name),
        settings=parsed.settings,
        origin=ProfileOrigin.IMPORTED,
        origin_ref=(parsed.exported_from.model_dump(mode="json") if parsed.exported_from else {})
        | {"name": parsed.name},
        by=operator.principal_id,
    )
    return _view(session, request, profile)


@router.post("/check", response_model=ProfileCheck, responses=REFUSALS)
def check_profile(
    request: Request,
    session: DbSession,
    _: ProfileManager,
    document: Annotated[Any, Body(description="An argus-run-profile document to check")],
) -> ProfileCheck:
    """Every problem an import of this document would meet; saves nothing."""

    parsed, problems, _reason = parse_document(document)
    if parsed is not None:
        problems = _resolve(session, request, parsed.settings)
    return ProfileCheck(valid=not problems, problems=_problems(problems))


@router.get("/{profile_id}", response_model=ProfileView, responses=REFUSALS)
def read_profile(
    profile_id: UUID, request: Request, session: DbSession, _: ProfileManager
) -> ProfileView:
    return _view(session, request, _existing(session, profile_id))


@router.put("/{profile_id}/settings", response_model=ProfileView, responses=REFUSALS)
def edit_profile(
    profile_id: UUID,
    body: EditProfileRequest,
    request: Request,
    session: DbSession,
    operator: ProfileManager,
) -> ProfileView:
    """Replace the settings (new revision). Runs already started keep their own snapshot."""

    lock_for_write(session)
    profile = _existing(session, profile_id)
    if (
        body.settings.digest() == profile.settings_sha256
        and body.expected_revision == profile.revision
    ):
        raise RejectionError(409, RejectionReason.INVALID_TRANSITION, "the edit changes nothing")
    _require_resolved(session, request, body.settings, "the edited profile does not resolve")
    _apply(
        session,
        profile,
        body.expected_revision,
        {
            "settings_json": body.settings.model_dump_json(),
            "settings_sha256": body.settings.digest(),
        },
        operator.principal_id,
    )
    return _view(session, request, profile)


@router.post("/{profile_id}/rename", response_model=ProfileView, responses=REFUSALS)
def rename_profile(
    profile_id: UUID,
    body: RenameProfileRequest,
    request: Request,
    session: DbSession,
    operator: ProfileManager,
) -> ProfileView:
    _require_no_credentials({"name": body.name})
    lock_for_write(session)
    profile = _existing(session, profile_id)
    if body.name == profile.name and body.expected_revision == profile.revision:
        raise RejectionError(409, RejectionReason.INVALID_TRANSITION, "the name is unchanged")
    _require_free_name(session, body.name, besides=profile.profile_id)
    _apply(session, profile, body.expected_revision, {"name": body.name}, operator.principal_id)
    return _view(session, request, profile)


@router.post(
    "/{profile_id}/duplicate", status_code=201, response_model=ProfileView, responses=REFUSALS
)
def duplicate_profile(
    profile_id: UUID,
    request: Request,
    session: DbSession,
    operator: ProfileManager,
    body: DuplicateProfileRequest | None = None,
) -> ProfileView:
    """A new profile with the same settings; the copy and the original then change separately."""

    lock_for_write(session)
    source = _existing(session, profile_id)
    if body is not None and body.name is not None:
        _require_no_credentials({"name": body.name})
        _require_free_name(session, body.name)
        name = body.name
    else:
        name = _free_name(session, f"{source.name[:93]} (copy)")
    profile = _insert(
        session,
        name=name,
        settings=ProfileSettings.model_validate_json(source.settings_json),
        origin=ProfileOrigin.DUPLICATED,
        origin_ref={
            "profile_id": str(source.profile_id),
            "revision": source.revision,
            "settings_sha256": source.settings_sha256,
        },
        by=operator.principal_id,
    )
    return _view(session, request, profile)


@router.get("/{profile_id}/export", response_model=ProfileDocument, responses=REFUSALS)
def export_profile(profile_id: UUID, session: DbSession, _: ProfileManager) -> ProfileDocument:
    """The portable JSON document: supported settings only, never credentials or IDs to reuse."""

    profile = _existing(session, profile_id)
    return ProfileDocument(
        format=DOCUMENT_FORMAT,
        schema_version=SCHEMA_VERSION,
        name=profile.name,
        settings=ProfileSettings.model_validate_json(profile.settings_json),
        exported_from=ExportProvenance(
            profile_id=profile.profile_id,
            revision=profile.revision,
            settings_sha256=profile.settings_sha256,
            exported_at=datetime.now(UTC),
        ),
    )
