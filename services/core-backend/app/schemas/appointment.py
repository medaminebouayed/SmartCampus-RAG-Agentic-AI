"""Compatibilité : anciens noms de DTO rendez-vous (voir ``appointments.py``)."""

from app.schemas.appointments import (
    AppointmentCreateRequest as AppointmentCreate,
    AppointmentRescheduleRequest as AppointmentUpdate,
    AppointmentResponse,
    InterviewDecisionRequest as AppointmentOutcomeRequest,
    SlotResponse,
)

__all__ = [
    "AppointmentCreate", "AppointmentUpdate", "AppointmentResponse",
    "AppointmentOutcomeRequest", "SlotResponse",
]
