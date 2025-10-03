"""Pydantic models for evaluator outputs and data structures."""

from datetime import datetime
from typing import Dict, List, Optional, Any
from pydantic import BaseModel, Field


class PageSnapshot(BaseModel):
    """Comprehensive snapshot of a crawled page with all extracted data."""
    url: str
    fetched_at: datetime
    final_url: str
    status: int
    render_mode: str  # 'server' or 'js'
    robots_ok: bool
    cache_hit: bool
    headers: Dict[str, str]
    html_hash: str
    html: str
    text: str
    
    # Enhanced extraction fields
    title: Optional[str] = None
    meta_description: Optional[str] = None
    meta_keywords: Optional[str] = None
    canonical_url: Optional[str] = None
    language: Optional[str] = None
    charset: Optional[str] = None
    
    # Open Graph data
    og_title: Optional[str] = None
    og_description: Optional[str] = None
    og_image: Optional[str] = None
    og_url: Optional[str] = None
    og_type: Optional[str] = None
    og_site_name: Optional[str] = None
    
    # Twitter Card data
    twitter_card: Optional[str] = None
    twitter_title: Optional[str] = None
    twitter_description: Optional[str] = None
    twitter_image: Optional[str] = None
    
    # Structured data
    json_ld: List[Dict] = []
    microdata: List[Dict] = []
    rdfa: List[Dict] = []
    
    # Content analysis
    headings: Dict[str, List[str]] = {}  # h1, h2, h3, h4, h5, h6
    links: List[Dict[str, str]] = []  # {url, text, title}
    images: List[Dict[str, str]] = []  # {src, alt, title}
    tables: List[Dict] = []  # Table data
    lists: List[Dict] = []  # ul, ol data
    
    # Technical SEO
    robots_meta: Optional[str] = None
    viewport: Optional[str] = None
    hreflang: List[Dict[str, str]] = []
    
    # Content metrics
    word_count: int = 0
    reading_time: int = 0  # estimated minutes
    paragraph_count: int = 0
    sentence_count: int = 0
    
    # Accessibility
    images_without_alt: int = 0
    links_without_text: int = 0
    heading_structure_score: float = 0.0
    
    # Performance indicators
    load_time: Optional[float] = None
    content_size: int = 0
    image_count: int = 0
    script_count: int = 0
    stylesheet_count: int = 0
    
    # Crawl4AI specific extractions
    markdown: Optional[str] = None
    readability_text: Optional[str] = None
    raw_text: Optional[str] = None
    screenshot_path: Optional[str] = None
    extracted_content: Optional[Dict] = None  # Any custom extraction results
    crawl4ai_metadata: Optional[Dict] = None  # Additional Crawl4AI metadata


class EvalResult(BaseModel):
    """Result from a single evaluator criterion."""
    criterion: str
    url: str
    score_0to5: float
    score_0to100: int
    subscores: Dict[str, float]
    evidence: Dict[str, List[str]]
    red_flags: List[str]
    top_fixes: List[str]
    evidence_to_recommendations: Optional[Dict[str, Dict[str, Any]]] = None
    model_id: str
    prompt_version: str = "1.0"
    evaluated_at: datetime


class CompositeScore(BaseModel):
    """Composite score combining all criteria."""
    url: str
    weights: Dict[str, float] = Field(default_factory=lambda: {
        "answerability": 0.30,
        "trust": 0.30,
        "rag_structure": 0.25,
        "schema": 0.15
    })
    total_0to100: float
    inputs: Dict[str, int]  # Individual scores
    computed_at: datetime


class RecommendationItem(BaseModel):
    """Individual recommendation item."""
    title: str
    description: str
    implementation: str
    example: str
    impact: str
    effort: str  # "low", "medium", "high"
    priority: int


class ContentAnalysis(BaseModel):
    """Content analysis summary."""
    main_topic: str
    target_queries: List[str]
    missing_elements: List[str]
    strengths: List[str]
    weaknesses: List[str]


class AISearchScoreBreakdown(BaseModel):
    """AI search score analysis."""
    current_score: float
    potential_score: float
    improvement_potential: str  # "high", "medium", "low"
    key_blockers: List[str]
    biggest_opportunities: List[str]


class RecommendationsResult(BaseModel):
    """Detailed recommendations for AI search optimization."""
    criterion: str
    url: str
    overall_priority: str  # "high", "medium", "low"
    quick_wins: List[RecommendationItem]
    content_improvements: List[RecommendationItem]
    technical_improvements: List[RecommendationItem]
    schema_improvements: List[RecommendationItem]
    content_analysis: ContentAnalysis
    ai_search_score_breakdown: AISearchScoreBreakdown
    model_id: Optional[str] = None
    prompt_version: str = "1.0"
    evaluated_at: Optional[datetime] = None


class AuditResult(BaseModel):
    """Complete audit result for a single URL."""
    url: str
    page_snapshot: Optional[PageSnapshot] = None
    answerability: Optional[EvalResult] = None
    trust: Optional[EvalResult] = None
    rag_structure: Optional[EvalResult] = None
    schema_eval: Optional[EvalResult] = None  # Renamed to avoid shadowing BaseModel.schema
    composite: Optional[CompositeScore] = None
    recommendations: Optional[RecommendationsResult] = None
    error: Optional[str] = None


class URLList(BaseModel):
    """Input URL list schema."""
    urls: List[str]
