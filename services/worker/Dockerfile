# Reuse the API image so the queue consumer can always perform the safe
# inspect/recommend phases.  Production R execution is enabled by rebuilding
# this image with the optional R runtime when its package source is reachable.
FROM medstatforge-api:latest
CMD ["python", "-m", "app.worker"]
