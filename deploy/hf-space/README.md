---
title: Throughline
sdk: docker
app_port: 7860
pinned: false
short_description: Ask questions over news sources and watch the answers change, with citations.
---

# Throughline

Throughline answers questions from the sources you give it, with a citation for every claim,
and tells you when a new article changes an answer.

This Space is the hosted copy of the project. Open the app, try one of the three example
questions (they replay stored answers and need no key), or paste your own free Gemini key in the
left panel to ask your own questions and add your own articles.

This hosted copy uses SelfGraph's SQLite backend because free hosts cannot run the HydraDB
container; the benchmark and demo ran on HydraDB 0.5.0. Source, benchmark and the HydraDB setup:
https://github.com/DevloperHS/throughline
