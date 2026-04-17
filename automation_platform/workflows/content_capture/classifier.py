"""Content classifier.

Classifies captured items by type and topic.  Supported classifications:
- knowledge_base: Technical knowledge entries
- post_draft: Blog post or social media drafts
- mentoring_note: Mentoring and coaching notes
- prompt_library: Reusable prompt templates
- study_card: Study/flashcard material
- reusable_explanation: Reusable technical explanations

Validates: Requirements 25.1, 25.2
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

logger = logging.getLogger("autoplatform.content_capture.classifier")


# ---------------------------------------------------------------------------
# Classification types
# ---------------------------------------------------------------------------

VALID_CLASSIFICATIONS = {
    "knowledge_base",
    "post_draft",
    "mentoring_note",
    "prompt_library",
    "study_card",
    "reusable_explanation",
}

# Keyword-based topic detection (simple heuristic — AI integration later)
TOPIC_KEYWORDS: dict[str, list[str]] = {
    "python": ["python", "django", "flask", "fastapi", "pip", "pytest"],
    "javascript": ["javascript", "typescript", "react", "node", "npm", "vue"],
    "devops": ["docker", "kubernetes", "ci/cd", "terraform", "ansible", "aws"],
    "architecture": ["architecture", "design pattern", "microservice", "system design"],
    "career": ["interview", "resume", "job search", "career", "networking"],
    "leadership": ["leadership", "management", "mentoring", "coaching", "team"],
    "database": ["sql", "database", "postgres", "mongodb", "redis", "orm"],
}

# Keyword-based classification detection
CLASSIFICATION_KEYWORDS: dict[str, list[str]] = {
    "study_card": ["flashcard", "quiz", "study", "review question", "memorize"],
    "prompt_library": ["prompt", "template", "chatgpt", "llm", "ai prompt"],
    "mentoring_note": ["mentoring", "coaching", "advice", "guidance", "feedback"],
    "post_draft": ["blog", "post", "article", "publish", "draft"],
    "reusable_explanation": ["explanation", "how to", "tutorial", "guide", "walkthrough"],
}


@dataclass
class ClassificationResult:
    """Result of content classification."""

    classification: str
    topic: str
    confidence: float  # 0.0 to 1.0


def classify_content(
    content: str,
    source_type: str = "",
) -> ClassificationResult:
    """Classify content by type and topic.

    Uses keyword-based heuristics for classification.  AI-powered
    classification will be integrated later.

    Parameters
    ----------
    content:
        The text content to classify.
    source_type:
        The source type hint (e.g. "voice_note", "markdown", "chatgpt").

    Returns
    -------
    ClassificationResult
        The classification result with type, topic, and confidence.
    """
    content_lower = content.lower()

    # Detect topic
    topic = _detect_topic(content_lower)

    # Detect classification
    classification = _detect_classification(content_lower, source_type)

    confidence = 0.5  # Default medium confidence for keyword matching

    logger.debug(
        "Classified content: type=%s, topic=%s, confidence=%.2f",
        classification,
        topic,
        confidence,
    )

    return ClassificationResult(
        classification=classification,
        topic=topic,
        confidence=confidence,
    )


def _detect_topic(content_lower: str) -> str:
    """Detect the primary topic from content using keyword matching."""
    best_topic = "general"
    best_score = 0

    for topic, keywords in TOPIC_KEYWORDS.items():
        score = sum(1 for kw in keywords if kw in content_lower)
        if score > best_score:
            best_score = score
            best_topic = topic

    return best_topic


def _detect_classification(content_lower: str, source_type: str) -> str:
    """Detect the classification type from content and source type."""
    # Check source type hints first
    source_map: dict[str, str] = {
        "voice_note": "knowledge_base",
        "chatgpt": "knowledge_base",
        "study_note": "study_card",
        "prompt": "prompt_library",
        "blog_draft": "post_draft",
    }
    if source_type in source_map:
        return source_map[source_type]

    # Keyword-based detection
    best_classification = "knowledge_base"  # default
    best_score = 0

    for classification, keywords in CLASSIFICATION_KEYWORDS.items():
        score = sum(1 for kw in keywords if kw in content_lower)
        if score > best_score:
            best_score = score
            best_classification = classification

    return best_classification
