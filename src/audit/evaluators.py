"""LLM evaluators for AI search readiness assessment."""

import json
import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional
import concurrent.futures

from openai import OpenAI
from tenacity import retry, stop_after_attempt, wait_exponential

from .schemas import EvalResult, RecommendationsResult, RecommendationItem, ContentAnalysis, AISearchScoreBreakdown

logger = logging.getLogger(__name__)


class EvaluatorClient:
    """Client for running LLM-based evaluations."""
    
    def __init__(
        self,
        api_key: Optional[str] = None,
        model: str = "gpt-4o-mini",
        temperature: float = 0.1,
        max_retries: int = 3,
        max_context_chars: int = 500000,
        allow_truncation: bool = False
    ):
        """Initialize the evaluator client.
        
        Args:
            api_key: OpenAI API key (defaults to env var)
            model: OpenAI model to use
            temperature: Temperature for generation
            max_retries: Maximum retry attempts
            max_context_chars: Maximum characters to send to LLM (default: 500k)
        """
        self.api_key = api_key or os.getenv("OPENAI_API_KEY")
        if not self.api_key:
            raise ValueError("OpenAI API key not provided")
        
        self.client = OpenAI(api_key=self.api_key)
        self.model = model
        self.temperature = temperature
        self.max_retries = max_retries
        self.max_context_chars = max_context_chars
        self.allow_truncation = allow_truncation
        
        # Load evaluation prompts
        self.prompts = self._load_prompts()
    
    def _load_prompts(self) -> Dict[str, str]:
        """Load evaluation prompts from files."""
        prompts = {}
        prompt_dir = Path("prompts")
        
        prompt_files = {
            "answerability": "answerability.txt",
            "trust": "trust.txt", 
            "rag_structure": "rag_structure.txt",
            "schema": "schema.txt",
            "recommendations": "recommendations.txt"
        }
        
        for key, filename in prompt_files.items():
            prompt_path = prompt_dir / filename
            if prompt_path.exists():
                with open(prompt_path, 'r', encoding='utf-8') as f:
                    prompts[key] = f.read()
            else:
                logger.warning(f"Prompt file not found: {prompt_path}")
                prompts[key] = ""
        
        return prompts
    
    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=4, max=10)
    )
    def _call_llm(self, prompt: str, url: str, html: str, text: str = "") -> Dict:
        """Call the LLM with retry logic and JSON validation."""
        # Smart truncation based on token estimation
        # Rough estimate: 1 token ≈ 4 characters for English text
        # Leave buffer for prompt and response
        max_tokens = 120000  # Leave 8k tokens for prompt and response
        max_chars = max_tokens * 3  # Conservative estimate: 3 chars per token
        
        # Calculate total content size
        total_content = f"{prompt}\n\nHTML:\n{html}\n\nTEXT:\n{text}"
        estimated_tokens = len(total_content) // 3
        
        if self.allow_truncation and estimated_tokens > max_tokens:
            # Calculate how much to truncate
            chars_to_remove = (estimated_tokens - max_tokens) * 3
            truncate_html = len(html) > chars_to_remove
            truncate_text = len(text) > chars_to_remove
            
            if truncate_html:
                new_html_len = max(0, len(html) - chars_to_remove)
                logger.warning(f"HTML too large ({len(html)} chars), truncating to {new_html_len} chars for {url}")
                html = html[:new_html_len] + "\n\n[CONTENT TRUNCATED DUE TO LENGTH]"
            
            if truncate_text:
                new_text_len = max(0, len(text) - chars_to_remove)
                logger.warning(f"Text too large ({len(text)} chars), truncating to {new_text_len} chars for {url}")
                text = text[:new_text_len] + "\n\n[CONTENT TRUNCATED DUE TO LENGTH]"
        
        # Replace placeholders in prompt
        formatted_prompt = prompt.replace("{{url}}", url)
        formatted_prompt = formatted_prompt.replace("{{page_html}}", html)
        formatted_prompt = formatted_prompt.replace("{{page_text}}", text)
        
        try:
            response = self.client.chat.completions.create(
                model=self.model,
                temperature=self.temperature,
                messages=[
                    {"role": "system", "content": formatted_prompt + "\n\nIMPORTANT: You must respond with valid JSON only. No additional text, explanations, or markdown formatting."}
                ],
                max_tokens=4000
            )
            
            content = response.choices[0].message.content.strip()
            
            # Validate JSON response
            try:
                result = json.loads(content)
                return result
            except json.JSONDecodeError as e:
                logger.warning(f"Invalid JSON response for {url}: {e}")
                # Try to extract JSON from response
                if "```json" in content:
                    json_start = content.find("```json") + 7
                    json_end = content.find("```", json_start)
                    if json_end > json_start:
                        json_content = content[json_start:json_end].strip()
                        try:
                            return json.loads(json_content)
                        except json.JSONDecodeError:
                            pass
                
                # Try to find JSON object in the content
                if "{" in content and "}" in content:
                    start = content.find("{")
                    end = content.rfind("}") + 1
                    if start < end:
                        json_content = content[start:end]
                        try:
                            return json.loads(json_content)
                        except json.JSONDecodeError:
                            pass
                
                # Fallback: return error result
                return {
                    "criterion": "Unknown",
                    "url": url,
                    "score_0to5": 0.0,
                    "score_0to100": 0,
                    "subscores": {},
                    "evidence": {},
                    "red_flags": ["Invalid JSON response from LLM"],
                    "top_fixes": ["Fix LLM response format"]
                }
                
        except Exception as e:
            logger.error(f"LLM call failed for {url}: {e}")
            raise
    
    def evaluate_answerability(self, url: str, html: str, text: str = "", page_snapshot = None) -> EvalResult:
        """Evaluate answerability criteria with comprehensive data."""
        prompt = self.prompts.get("answerability", "")
        if not prompt:
            raise ValueError("Answerability prompt not loaded")
        
        # Build rich context for answerability analysis
        context = self._build_answerability_context(url, html, text, page_snapshot)
        
        result = self._call_llm(prompt, url, context, "")
        return self._parse_eval_result(result, "Answerability")
    
    def evaluate_trust(self, url: str, html: str, text: str = "", page_snapshot = None) -> EvalResult:
        """Evaluate trust and provenance criteria with comprehensive data."""
        prompt = self.prompts.get("trust", "")
        if not prompt:
            raise ValueError("Trust prompt not loaded")
        
        # Build rich context for trust analysis
        context = self._build_trust_context(url, html, text, page_snapshot)
        
        result = self._call_llm(prompt, url, context, "")
        return self._parse_eval_result(result, "Trust & Provenance")
    
    def evaluate_rag_structure(self, url: str, html: str, text: str = "", page_snapshot = None) -> EvalResult:
        """Evaluate RAG-friendly structure criteria with comprehensive data."""
        prompt = self.prompts.get("rag_structure", "")
        if not prompt:
            raise ValueError("RAG structure prompt not loaded")
        
        # Build rich context for RAG structure analysis
        context = self._build_rag_context(url, html, text, page_snapshot)
        
        result = self._call_llm(prompt, url, context, "")
        return self._parse_eval_result(result, "RAG-Friendly Structure")
    
    def evaluate_schema(self, url: str, html: str, text: str = "", page_snapshot = None) -> EvalResult:
        """Evaluate schema and JSON-LD criteria using comprehensive extracted data."""
        prompt = self.prompts.get("schema", "")
        if not prompt:
            raise ValueError("Schema prompt not loaded")
        
        # Build rich context with extracted data
        context = self._build_schema_context(url, html, text, page_snapshot)
        
        result = self._call_llm(prompt, url, context, "")
        return self._parse_eval_result(result, "Schema / JSON-LD")
    
    def _build_schema_context(self, url: str, html: str, text: str, page_snapshot) -> str:
        """Build comprehensive context for schema evaluation."""
        if not page_snapshot:
            return html
        
        context_parts = [f"URL: {url}"]
        
        # Basic meta data
        if page_snapshot.title:
            context_parts.append(f"Title: {page_snapshot.title}")
        if page_snapshot.meta_description:
            context_parts.append(f"Meta Description: {page_snapshot.meta_description}")
        if page_snapshot.canonical_url:
            context_parts.append(f"Canonical URL: {page_snapshot.canonical_url}")
        if page_snapshot.language:
            context_parts.append(f"Language: {page_snapshot.language}")
        
        # Open Graph data
        og_data = []
        if page_snapshot.og_title:
            og_data.append(f"og:title: {page_snapshot.og_title}")
        if page_snapshot.og_description:
            og_data.append(f"og:description: {page_snapshot.og_description}")
        if page_snapshot.og_image:
            og_data.append(f"og:image: {page_snapshot.og_image}")
        if page_snapshot.og_type:
            og_data.append(f"og:type: {page_snapshot.og_type}")
        if og_data:
            context_parts.append("Open Graph Data:\n" + "\n".join(og_data))
        
        # Twitter Card data
        twitter_data = []
        if page_snapshot.twitter_card:
            twitter_data.append(f"twitter:card: {page_snapshot.twitter_card}")
        if page_snapshot.twitter_title:
            twitter_data.append(f"twitter:title: {page_snapshot.twitter_title}")
        if page_snapshot.twitter_description:
            twitter_data.append(f"twitter:description: {page_snapshot.twitter_description}")
        if twitter_data:
            context_parts.append("Twitter Card Data:\n" + "\n".join(twitter_data))
        
        # Structured data
        if page_snapshot.json_ld:
            context_parts.append(f"JSON-LD Found: {len(page_snapshot.json_ld)} items")
            for i, item in enumerate(page_snapshot.json_ld[:3]):  # Show first 3
                context_parts.append(f"JSON-LD {i+1}: {item.get('@type', 'Unknown')}")
        
        if page_snapshot.microdata:
            context_parts.append(f"Microdata Found: {len(page_snapshot.microdata)} items")
        
        if page_snapshot.rdfa:
            context_parts.append(f"RDFa Found: {len(page_snapshot.rdfa)} items")
        
        # Technical SEO
        if page_snapshot.robots_meta:
            context_parts.append(f"Robots Meta: {page_snapshot.robots_meta}")
        if page_snapshot.viewport:
            context_parts.append(f"Viewport: {page_snapshot.viewport}")
        
        # Content structure
        if page_snapshot.headings:
            context_parts.append("Headings Structure:")
            for level, headings in page_snapshot.headings.items():
                if headings:
                    context_parts.append(f"  {level.upper()}: {len(headings)} headings")
        
        # Add HTML for detailed analysis
        context_parts.append(f"\nHTML Content:\n{html[:2000]}...")
        
        return "\n\n".join(context_parts)
    
    def _build_answerability_context(self, url: str, html: str, text: str, page_snapshot) -> str:
        """Build comprehensive context for answerability evaluation."""
        if not page_snapshot:
            return html
        
        context_parts = [f"URL: {url}"]
        
        # Content structure analysis
        if page_snapshot.headings:
            context_parts.append("Content Structure:")
            for level, headings in page_snapshot.headings.items():
                if headings:
                    context_parts.append(f"  {level.upper()}: {len(headings)} headings")
                    for i, heading in enumerate(headings[:3]):  # Show first 3
                        context_parts.append(f"    - {heading}")
        
        # Tables and lists for structured content
        if page_snapshot.tables:
            context_parts.append(f"Tables Found: {len(page_snapshot.tables)}")
            for i, table in enumerate(page_snapshot.tables[:2]):  # Show first 2
                if table.get('caption'):
                    context_parts.append(f"  Table {i+1}: {table['caption']}")
                if table.get('headers'):
                    context_parts.append(f"    Headers: {', '.join(table['headers'])}")
        
        if page_snapshot.lists:
            context_parts.append(f"Lists Found: {len(page_snapshot.lists)}")
        
        # Content metrics
        context_parts.append(f"Content Metrics:")
        context_parts.append(f"  Word Count: {page_snapshot.word_count}")
        context_parts.append(f"  Reading Time: {page_snapshot.reading_time} minutes")
        context_parts.append(f"  Paragraphs: {page_snapshot.paragraph_count}")
        
        # Add main content
        context_parts.append(f"\nMain Content:\n{text[:3000]}...")
        
        return "\n\n".join(context_parts)
    
    def _build_trust_context(self, url: str, html: str, text: str, page_snapshot) -> str:
        """Build comprehensive context for trust evaluation."""
        if not page_snapshot:
            return html
        
        context_parts = [f"URL: {url}"]
        
        # Basic metadata
        if page_snapshot.title:
            context_parts.append(f"Title: {page_snapshot.title}")
        if page_snapshot.meta_description:
            context_parts.append(f"Meta Description: {page_snapshot.meta_description}")
        
        # Author and publication info
        if page_snapshot.meta_keywords:
            context_parts.append(f"Keywords: {page_snapshot.meta_keywords}")
        
        # Links analysis for credibility
        if page_snapshot.links:
            external_links = [link for link in page_snapshot.links if link['url'].startswith('http') and not link['url'].startswith(url)]
            context_parts.append(f"External Links: {len(external_links)}")
            for i, link in enumerate(external_links[:5]):  # Show first 5
                context_parts.append(f"  - {link['text']} -> {link['url']}")
        
        # Domain analysis
        from urllib.parse import urlparse
        domain = urlparse(url).netloc
        context_parts.append(f"Domain: {domain}")
        
        # Content freshness indicators
        context_parts.append(f"Content Size: {page_snapshot.content_size} bytes")
        context_parts.append(f"Word Count: {page_snapshot.word_count}")
        
        # Add main content
        context_parts.append(f"\nMain Content:\n{text[:3000]}...")
        
        return "\n\n".join(context_parts)
    
    def _build_rag_context(self, url: str, html: str, text: str, page_snapshot) -> str:
        """Build comprehensive context for RAG structure evaluation."""
        if not page_snapshot:
            return html
        
        context_parts = [f"URL: {url}"]
        
        # HTML structure analysis
        context_parts.append("HTML Structure Analysis:")
        context_parts.append(f"  Scripts: {page_snapshot.script_count}")
        context_parts.append(f"  Stylesheets: {page_snapshot.stylesheet_count}")
        context_parts.append(f"  Images: {page_snapshot.image_count}")
        context_parts.append(f"  Content Size: {page_snapshot.content_size} bytes")
        
        # Heading structure
        if page_snapshot.headings:
            context_parts.append("Heading Structure:")
            for level, headings in page_snapshot.headings.items():
                if headings:
                    context_parts.append(f"  {level.upper()}: {len(headings)} headings")
            context_parts.append(f"  Structure Score: {page_snapshot.heading_structure_score}/2.0")
        
        # Accessibility indicators
        context_parts.append("Accessibility Indicators:")
        context_parts.append(f"  Images without alt text: {page_snapshot.images_without_alt}")
        context_parts.append(f"  Links without text: {page_snapshot.links_without_text}")
        
        # Content organization
        if page_snapshot.tables:
            context_parts.append(f"Tables: {len(page_snapshot.tables)} (good for structured data)")
        if page_snapshot.lists:
            context_parts.append(f"Lists: {len(page_snapshot.lists)} (good for Q&A format)")
        
        # Technical SEO
        if page_snapshot.canonical_url:
            context_parts.append(f"Canonical URL: {page_snapshot.canonical_url}")
        if page_snapshot.robots_meta:
            context_parts.append(f"Robots Meta: {page_snapshot.robots_meta}")
        
        # Add main content
        context_parts.append(f"\nMain Content:\n{text[:3000]}...")
        
        return "\n\n".join(context_parts)
    
    def evaluate_recommendations(self, url: str, html: str, text: str, evals: Dict[str, EvalResult], page_snapshot=None) -> RecommendationsResult:
        """Evaluate detailed recommendations based on all audit results and page evidence."""
        prompt = self.prompts.get("recommendations", "")
        if not prompt:
            raise ValueError("Recommendations prompt not loaded")
        
        # Build compact context with evaluator summaries
        eval_summary = self._build_eval_summary(evals)
        
        # Create context for recommendations with page evidence
        context_parts = [
            f"URL: {url}",
            "EVALUATION RESULTS:",
            eval_summary,
            "PAGE EVIDENCE:",
        ]
        if page_snapshot:
            # Meta
            if page_snapshot.title:
                context_parts.append(f"Title: {page_snapshot.title}")
            if page_snapshot.meta_description:
                context_parts.append(f"Meta Description: {page_snapshot.meta_description}")
            if page_snapshot.canonical_url:
                context_parts.append(f"Canonical: {page_snapshot.canonical_url}")
            # OG/Twitter
            if page_snapshot.og_title or page_snapshot.twitter_title:
                ogt = []
                if page_snapshot.og_title:
                    ogt.append(f"og:title={page_snapshot.og_title}")
                if page_snapshot.twitter_title:
                    ogt.append(f"twitter:title={page_snapshot.twitter_title}")
                context_parts.append("Social Meta: " + ", ".join(ogt))
            # Structured
            context_parts.append(f"JSON-LD items: {len(page_snapshot.json_ld) if page_snapshot.json_ld else 0}")
            context_parts.append(f"Microdata items: {len(page_snapshot.microdata) if page_snapshot.microdata else 0}")
            context_parts.append(f"RDFa items: {len(page_snapshot.rdfa) if page_snapshot.rdfa else 0}")
            # Headings snapshot
            if page_snapshot.headings:
                h1s = page_snapshot.headings.get('h1', [])
                context_parts.append(f"H1 count: {len(h1s)}")
                if h1s:
                    context_parts.append(f"First H1: {h1s[0][:120]}")
        
        # Add limited content tails for grounding
        context_parts.append(f"HTML (truncated): {html[:1500]}...")
        context_parts.append(f"TEXT (truncated): {text[:1500]}...")
        context = "\n".join(context_parts)
        
        try:
            result = self._call_llm(prompt, url, context, "")
            return self._parse_recommendations_result(result, url)
        except Exception as e:
            logger.error(f"Recommendations evaluation failed for {url}: {e}")
            return self._create_fallback_recommendations(url, str(e))
    
    def _build_eval_summary(self, evals: Dict[str, EvalResult]) -> str:
        """Build a compact summary of evaluation results."""
        summary = []
        for criterion, result in evals.items():
            if result:
                summary.append(f"{criterion.upper()}: {result.score_0to100}/100")
                summary.append(f"  Red Flags: {', '.join(result.red_flags[:2])}")
                summary.append(f"  Top Fixes: {', '.join(result.top_fixes[:2])}")
                summary.append("")
        return "\n".join(summary)
    
    def _parse_recommendations_result(self, result: Dict, url: str) -> RecommendationsResult:
        """Parse LLM result into RecommendationsResult object."""
        try:
            # Parse recommendation items
            quick_wins = [self._parse_recommendation_item(item) for item in result.get("quick_wins", [])]
            content_improvements = [self._parse_recommendation_item(item) for item in result.get("content_improvements", [])]
            technical_improvements = [self._parse_recommendation_item(item) for item in result.get("technical_improvements", [])]
            schema_improvements = [self._parse_recommendation_item(item) for item in result.get("schema_improvements", [])]
            
            # Parse content analysis
            content_analysis_data = result.get("content_analysis", {})
            content_analysis = ContentAnalysis(
                main_topic=content_analysis_data.get("main_topic", ""),
                target_queries=content_analysis_data.get("target_queries", []),
                missing_elements=content_analysis_data.get("missing_elements", []),
                strengths=content_analysis_data.get("strengths", []),
                weaknesses=content_analysis_data.get("weaknesses", [])
            )
            
            # Parse AI search score breakdown
            score_data = result.get("ai_search_score_breakdown", {})
            ai_search_score_breakdown = AISearchScoreBreakdown(
                current_score=float(score_data.get("current_score", 0)),
                potential_score=float(score_data.get("potential_score", 0)),
                improvement_potential=score_data.get("improvement_potential", "medium"),
                key_blockers=score_data.get("key_blockers", []),
                biggest_opportunities=score_data.get("biggest_opportunities", [])
            )
            
            return RecommendationsResult(
                criterion=result.get("criterion", "AI Search Optimization Recommendations"),
                url=url,
                overall_priority=result.get("overall_priority", "medium"),
                quick_wins=quick_wins,
                content_improvements=content_improvements,
                technical_improvements=technical_improvements,
                schema_improvements=schema_improvements,
                content_analysis=content_analysis,
                ai_search_score_breakdown=ai_search_score_breakdown,
                model_id=self.model,
                prompt_version="1.0",
                evaluated_at=datetime.now()
            )
        except Exception as e:
            logger.error(f"Failed to parse recommendations result: {e}")
            return self._create_fallback_recommendations(url, f"Parse error: {e}")
    
    def _parse_recommendation_item(self, item: Dict) -> RecommendationItem:
        """Parse individual recommendation item."""
        return RecommendationItem(
            title=item.get("title", ""),
            description=item.get("description", ""),
            implementation=item.get("implementation", ""),
            example=item.get("example", ""),
            impact=item.get("impact", ""),
            effort=item.get("effort", "medium"),
            priority=int(item.get("priority", 1))
        )
    
    def _create_fallback_recommendations(self, url: str, error: str) -> RecommendationsResult:
        """Create non-generic fallback recommendations derived from errors/evidence."""
        quick_wins: List[RecommendationItem] = []
        # Map common errors to concrete actions
        if "context" in error.lower():
            quick_wins.append(RecommendationItem(
                title="Chunk long content into FAQ and section summaries",
                description="Content exceeded model context; add section-level summaries and an FAQ block",
                implementation="Add <section id='summary'> with 5-7 bullets per main heading; add <h2>FAQ</h2> with 5 Q/A",
                example="<h2>Key Takeaways</h2><ul><li>Point A...</li></ul>",
                impact="Improves answerability and reduces truncation",
                effort="low",
                priority=1
            ))
        else:
            quick_wins.append(RecommendationItem(
                title="Stabilize page accessibility for crawlers",
                description="Crawl failed; ensure server returns 200 with basic meta and minimal blocking",
                implementation="Allow public GET, return <title>, <meta name='description'>, canonical, basic OG tags",
                example="<link rel='canonical' href='https://example.com/page'>",
                impact="Ensures the page is indexable and analyzable",
                effort="low",
                priority=1
            ))
        return RecommendationsResult(
            criterion="AI Search Optimization Recommendations",
            url=url,
            overall_priority="high",
            quick_wins=quick_wins,
            content_improvements=[],
            technical_improvements=[],
            schema_improvements=[],
            content_analysis=ContentAnalysis(
                main_topic="Unknown - evaluation failed",
                target_queries=[],
                missing_elements=["Evaluation failed"],
                strengths=[],
                weaknesses=[f"Evaluation error: {error}"]
            ),
            ai_search_score_breakdown=AISearchScoreBreakdown(
                current_score=0,
                potential_score=50,
                improvement_potential="high",
                key_blockers=[f"Evaluation failed: {error}"],
                biggest_opportunities=["Stabilize accessibility; re-run audit"]
            ),
            model_id=self.model,
            prompt_version="1.0",
            evaluated_at=datetime.now()
        )
    
    def _parse_eval_result(self, result: Dict, criterion: str) -> EvalResult:
        """Parse LLM result into EvalResult object."""
        return EvalResult(
            criterion=criterion,
            url=result.get("url", ""),
            score_0to5=float(result.get("score_0to5", 0.0)),
            score_0to100=int(result.get("score_0to100", 0)),
            subscores=result.get("subscores", {}),
            evidence=result.get("evidence", {}),
            red_flags=result.get("red_flags", []),
            top_fixes=result.get("top_fixes", []),
            model_id=self.model,
            prompt_version="1.0",
            evaluated_at=datetime.now()
        )
    
    def evaluate_all_criteria(self, url: str, html: str, text: str = "", page_snapshot = None) -> Dict[str, EvalResult]:
        """Evaluate all four criteria for a URL with comprehensive data (runs in parallel)."""
        results: Dict[str, EvalResult] = {}

        def safe_call(name: str, fn):
            try:
                return name, fn()
            except Exception as e:
                logger.error(f"{name.title()} evaluation failed for {url}: {e}")
                fallback_name = {
                    "answerability": "Answerability",
                    "trust": "Trust & Provenance",
                    "rag_structure": "RAG-Friendly Structure",
                    "schema": "Schema / JSON-LD",
                }.get(name, name.title())
                return name, self._create_error_result(fallback_name, url, str(e))

        # Prepare callables for thread pool (methods are synchronous)
        tasks = {
            "answerability": lambda: self.evaluate_answerability(url, html, text, page_snapshot),
            "trust": lambda: self.evaluate_trust(url, html, text, page_snapshot),
            "rag_structure": lambda: self.evaluate_rag_structure(url, html, text, page_snapshot),
            "schema": lambda: self.evaluate_schema(url, html, text, page_snapshot),
        }

        # Limit workers to avoid rate limits; 4 is enough for our four evaluators
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
            future_to_name = {executor.submit(safe_call, name, fn): name for name, fn in tasks.items()}
            for future in concurrent.futures.as_completed(future_to_name):
                name, value = future.result()
                results[name] = value

        return results
    
    def _create_error_result(self, criterion: str, url: str, error: str) -> EvalResult:
        """Create an error result when evaluation fails."""
        return EvalResult(
            criterion=criterion,
            url=url,
            score_0to5=0.0,
            score_0to100=0,
            subscores={},
            evidence={},
            red_flags=[f"Evaluation failed: {error}"],
            top_fixes=["Fix evaluation error and retry"],
            model_id=self.model,
            prompt_version="1.0",
            evaluated_at=datetime.now()
        )

