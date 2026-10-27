"""Central API router — mounts all feature routers under /api/v1."""

from fastapi import APIRouter

from app.api.routes import (
    attendance,
    attendance_intake,
    audit,
    auth,
    bulk_operations,
    centres,
    certificate_types,
    check_in_policy,
    duplicate_matching,
    events,
    files,
    hosted_guests,
    id_cards,
    identifiers,
    person_deletion,
    phone_tree,
    qr_credentials,
    reports_allocation,
    reports_attendance,
    reports_certificate,
    reports_compliance,
    reports_induction,
    reports_seva,
    roles,
    rotation,
    sangat,
    sangat_attendance,
    seva,
    seva_areas,
    seva_demand,
    sevadar_documents,
    sevadars,
    suburbs,
    temporary_subjects,
    tour,
    tour_eoi,
    users,
    waitlist,
)

api_router = APIRouter(prefix="/api/v1")

api_router.include_router(auth.router)
api_router.include_router(centres.router)
api_router.include_router(events.router)
api_router.include_router(bulk_operations.router)
api_router.include_router(sangat.router)
api_router.include_router(duplicate_matching.router)
api_router.include_router(sangat.families_router)
api_router.include_router(sevadars.router)
api_router.include_router(hosted_guests.router)
api_router.include_router(temporary_subjects.router)
api_router.include_router(attendance.router)
api_router.include_router(attendance.dashboard_router)
api_router.include_router(attendance_intake.router)
api_router.include_router(seva_areas.router)
api_router.include_router(seva.router)
api_router.include_router(seva_demand.router)
api_router.include_router(reports_allocation.router)
api_router.include_router(reports_attendance.router)
api_router.include_router(reports_compliance.router)
api_router.include_router(reports_induction.router)
api_router.include_router(reports_certificate.router)
api_router.include_router(reports_seva.router)
api_router.include_router(users.router)
api_router.include_router(roles.router)
api_router.include_router(waitlist.router)
api_router.include_router(rotation.router)
api_router.include_router(suburbs.router)
api_router.include_router(files.router)
api_router.include_router(identifiers.router)
api_router.include_router(phone_tree.router)
api_router.include_router(id_cards.router)
api_router.include_router(qr_credentials.router)
api_router.include_router(sangat_attendance.router)
api_router.include_router(audit.router)
api_router.include_router(sevadar_documents.router)
api_router.include_router(certificate_types.router)
api_router.include_router(check_in_policy.router)
api_router.include_router(tour.router)
api_router.include_router(tour_eoi.router)
api_router.include_router(person_deletion.router)
