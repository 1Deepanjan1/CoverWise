"""Shared AI building blocks for CoverWise AI services.

Everything sits behind small interfaces with two implementations:
- "fake": deterministic, offline, used for local development and unit tests;
- "azure": Azure OpenAI, used once real models are configured.
Select with the AI_PROVIDER environment variable (default: fake).
"""
