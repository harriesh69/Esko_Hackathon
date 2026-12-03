# Hosting the app (judges open a link, no install)

## The web app on Hugging Face Spaces (FastAPI + React)

Streamlit Cloud cannot run the FastAPI app. Hugging Face Spaces can, from the `Dockerfile` in the repo, for free.

1. Sign in at huggingface.co, choose **New Space**, SDK **Docker**, template **Blank**, hardware **CPU basic (free)**.
2. In the Space's **Settings → Variables and secrets**, add the secret `GEMINI_API_KEY` with your key.
3. Push the repo to the Space (it is a git remote): `git remote add space https://huggingface.co/spaces/<you>/<space>`
   then `git push space main`. Hugging Face asks for a write token as the password.
4. The build installs the packages and starts the app on port 7860; the Space page shows it.

The key lives only in the Space's secrets. `.env` is excluded from the image by `.dockerignore`. Uploaded files and
sessions are kept in memory, so a restart clears them. Render or Railway also work: point them at the same Dockerfile
and set `GEMINI_API_KEY` there.

## The Streamlit app

The app runs on Streamlit Community Cloud (free) from the GitHub repo. With a Gemini key stored as a host
secret, any email or marked-up PDF works. Without one, it runs offline from the committed cache: the samples
work, new requests do not.

### Streamlit Community Cloud

1. Push the repo to GitHub (it can stay private: Streamlit asks for access).
2. Go to share.streamlit.io, sign in with GitHub, choose **Create app → Deploy a public app from GitHub**.
3. Repository: your repo. Branch: `main`. Main file path: `streamlit_app.py`.
4. **Advanced settings → Python version:** 3.12.
5. **Advanced settings → Secrets:** paste, with your own new key:

   ```toml
   GEMINI_API_KEY = "your-new-key"
   LLM_PROVIDER = "gemini"
   LLM_BUDGET_USD = "2.00"
   ```

6. Deploy. The first start installs the packages, then the link works for anyone.

The key is stored by Streamlit, never in the repo (`.streamlit/secrets.toml` is gitignored). The budget cap
stops live calls once the estimated spend reaches it; the cached samples keep working after that.

## Before you share the link

- Rotate the key first if it was ever pasted anywhere, and put only the new one in the host's secrets.
- Open the link in a private window and run: the sample email, the sample .eml, the demo marked-up PDF,
  Before / after, and Verify with the demo version 2.
- Try one email of your own, to confirm live mode works.

## Running it locally the same way

```
.venv\Scripts\python -m streamlit run streamlit_app.py      # Windows
.venv/bin/python -m streamlit run streamlit_app.py          # macOS / Linux
```

With `GEMINI_API_KEY` in `.env` it runs live; without it, offline.
