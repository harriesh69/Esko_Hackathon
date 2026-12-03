# The web app (FastAPI + the built React frontend in web/dist) for Hugging Face Spaces or any Docker host.
# Spaces sets PORT=7860. Put GEMINI_API_KEY in the host's secrets; without it the app runs offline (samples only).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOST=0.0.0.0 PORT=7860 LLM_PROVIDER=gemini LLM_BUDGET_USD=2.00
RUN useradd -m -u 1000 app
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY --chown=app . .
RUN pip install --no-cache-dir --no-deps -e .

USER app
EXPOSE 7860
CMD ["python", "-m", "esko_brief.api"]
