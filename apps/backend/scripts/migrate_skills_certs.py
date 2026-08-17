"""Retired legacy skill migration entrypoint.

Skills are retired. Use ``migrate_certificates.py`` for the supported
certificate migration.
"""

from app.services.skill_retirement import deny_skill_import

deny_skill_import(writer="scripts/migrate_skills_certs.py")
