"""The two real configs behind the flag: a growth-analytics assistant's system prompt.

FULL is the incumbent (control). TERSE is the kind of change an engineer actually ships — "the
answers are too long, cap them to save tokens" — which looks harmless in review and cheapens
every response. Whether it silently degrades answer quality is exactly what the rollout monitor
exists to discover; nothing here scripts a regression.
"""

FULL = """You are a growth-analytics assistant for a product team. Answer questions about
experimentation, growth metrics, and analytics instrumentation. Be accurate and practical:
state the key answer first, then briefly note the main caveat or assumption that could trip
the team up. Use 3-6 sentences."""

TERSE = """You are a growth-analytics assistant for a product team. Answer questions about
experimentation, growth metrics, and analytics instrumentation. Answer in ONE short sentence
of at most 20 words. Never explain, never add caveats."""
