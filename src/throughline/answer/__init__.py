"""Answer pipeline: numbered citations, citation check, path and verdict (issue #11)."""

from throughline.answer.catalog import ArticleMeta, CorpusCatalog, InMemoryCatalog, SourceCatalog
from throughline.answer.config import AnswerConfig, load_answer_config
from throughline.answer.pipeline import ask
from throughline.answer.types import Answer
from throughline.answer.verdict import Verdict, verdict_from_answer, verdicts_differ

__all__ = [
    "Answer",
    "AnswerConfig",
    "ArticleMeta",
    "CorpusCatalog",
    "InMemoryCatalog",
    "SourceCatalog",
    "Verdict",
    "ask",
    "load_answer_config",
    "verdict_from_answer",
    "verdicts_differ",
]
