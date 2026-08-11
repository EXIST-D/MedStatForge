# Reuse the project's local API image; no host Python/R/skill path is mounted
# at runtime.  The skill is vendored as an immutable project integration.
FROM medstatforge-api:latest
COPY --chown=10001:10001 integrations/medical-analysis-skill /opt/medical-skill
ENV MEDICAL_SKILL_ROOT=/opt/medical-skill
CMD ["python", "-m", "app.worker"]
