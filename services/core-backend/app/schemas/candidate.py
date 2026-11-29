"""Compatibilité : anciens noms de DTO candidat, alignés sur les nouveaux contrats.

Les routeurs historiques importent encore ces alias ; ils pointent vers les DTOs
définis dans :mod:`app.schemas.candidates`, qui portent les noms exacts du DOCX.
"""

from app.schemas.candidates import (
    AssignmentRequest as AssignRequest,
    AssignmentResponse as AutoAssignResponse,
    CandidateCreateRequest as CandidateCreate,
    CandidateResponse,
    ProfilCreateRequest as CandidateProfileUpdate,
)

__all__ = [
    "AssignRequest", "AutoAssignResponse", "CandidateCreate",
    "CandidateResponse", "CandidateProfileUpdate",
]
