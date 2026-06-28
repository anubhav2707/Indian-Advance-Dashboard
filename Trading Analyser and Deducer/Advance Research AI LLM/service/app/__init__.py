"""Package init.

Load `service/.env` (deterministic path, regardless of cwd) BEFORE any submodule
reads environment variables — so obs.py picks up LANGFUSE_*, llm.py picks up
LLM_MODEL_*, etc. Shell-exported vars still win (override=False by default).
Best-effort: if python-dotenv isn't installed, the app runs on real env vars only.
"""
import os

try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env"))
except Exception:
    pass
