"""Tests never use the real keys of the user: an empty value keeps `.env` from being taken."""
import os

for name in ('DEEPSEEK_API_KEY', 'GOOGLE_API_KEY', 'GEMINI_API_KEY', 'VOICEGEN_API_KEY', 'GROQ_API_KEY'):
    os.environ[name] = ''
