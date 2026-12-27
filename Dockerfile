FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 TWIGGY_DB=/data/twiggy.sqlite PORT=8000
WORKDIR /srv/twiggy
COPY requirements.txt .
RUN --mount=type=secret,id=ca_bundle if [ -f /run/secrets/ca_bundle ]; then export PIP_CERT=/run/secrets/ca_bundle; fi && pip install --no-cache-dir -r requirements.txt && useradd --create-home --uid 10001 twiggy && mkdir /data && chown twiggy /data
COPY --chown=twiggy app app
COPY --chown=twiggy static static
COPY --chown=twiggy data/restaurants.json data/dishes.json data/
USER twiggy
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import os,urllib.request; urllib.request.urlopen('http://localhost:'+os.environ['PORT']+'/api/health',timeout=3)"
CMD ["sh","-c","exec python -m uvicorn app.main:app --host 0.0.0.0 --port \"$PORT\""]
