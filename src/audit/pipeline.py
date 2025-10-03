"""Main pipeline orchestrator for the AI Search Auditor."""

import asyncio
import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from dotenv import load_dotenv

from .crawl import CrawlManager
from .evaluators import EvaluatorClient
from .normalize import ContentNormalizer
from .schemas import AuditResult, CompositeScore, URLList

# Load environment variables from .env file
load_dotenv()

logger = logging.getLogger(__name__)


class AuditPipeline:
    """Main pipeline for auditing websites for AI search readiness."""
    
    def __init__(
        self,
        cache_dir: Path = Path("cache"),
        output_dir: Path = Path("out"),
        user_agent: str = "AI-AuditBot/0.1 (+contact@example.com)",
        respect_robots: bool = True,
        cache_mode: str = "enabled",
        js_policy: str = "auto",
        max_concurrency: int = 5,
        bypass_robots: bool = False,
        use_crawl4ai: bool = True,
        crawl4ai_mode: str = "auto",
        openai_api_key: Optional[str] = None,
        openai_model: str = "gpt-4o-mini",
        max_context_chars: int = 500000,
        allow_truncation: bool = False,
        with_recommendations: bool = True
    ):
        """Initialize the audit pipeline.
        
        Args:
            cache_dir: Directory for Crawl4AI cache
            output_dir: Directory for output files
            user_agent: User agent string for requests
            respect_robots: Whether to respect robots.txt
            cache_mode: Cache mode (enabled, read_only, write_only, bypass)
            js_policy: JS rendering policy (auto, off, on)
            max_concurrency: Maximum concurrent requests
            bypass_robots: Whether to bypass robots.txt checking (for testing)
            openai_api_key: OpenAI API key
            openai_model: OpenAI model to use
            max_context_chars: Maximum characters to send to LLM (default: 500k)
            with_recommendations: Whether to generate detailed recommendations (default: True)
        """
        self.cache_dir = cache_dir
        self.output_dir = output_dir
        self.max_concurrency = max_concurrency
        self.with_recommendations = with_recommendations
        
        # Initialize components
        self.crawl_manager = CrawlManager(
            cache_dir=cache_dir,
            user_agent=user_agent,
            respect_robots=respect_robots,
            cache_mode=cache_mode,
            js_policy=js_policy,
            max_concurrency=max_concurrency,
            bypass_robots=bypass_robots,
            use_crawl4ai=use_crawl4ai,
            crawl4ai_mode=crawl4ai_mode
        )
        
        self.evaluator_client = EvaluatorClient(
            api_key=openai_api_key,
            model=openai_model,
            max_context_chars=max_context_chars,
            allow_truncation=allow_truncation
        )
        
        self.normalizer = ContentNormalizer()
        
        # Create output directory
        self.output_dir.mkdir(parents=True, exist_ok=True)
        (self.output_dir / "logs").mkdir(exist_ok=True)
    
    def load_urls(self, urls_file: Path) -> List[str]:
        """Load URLs from JSON file.
        
        Args:
            urls_file: Path to JSON file containing URLs
            
        Returns:
            List of URLs to audit
        """
        import json
        
        with open(urls_file, 'r', encoding='utf-8') as f:
            data = json.load(f)
        
        if isinstance(data, dict) and 'urls' in data:
            urls = data['urls']
        elif isinstance(data, list):
            urls = data
        else:
            raise ValueError("Invalid URL file format. Expected {'urls': [...]} or [...]")
        
        # Validate URLs
        valid_urls = []
        for url in urls:
            if isinstance(url, str) and url.startswith(('http://', 'https://')):
                valid_urls.append(url)
            else:
                logger.warning(f"Invalid URL skipped: {url}")
        
        logger.info(f"Loaded {len(valid_urls)} valid URLs from {urls_file}")
        return valid_urls
    
    def compute_composite_score(self, eval_results: Dict[str, any]) -> CompositeScore:
        """Compute composite score from individual evaluation results.
        
        Args:
            eval_results: Dictionary with evaluation results
            
        Returns:
            Composite score object
        """
        weights = {
            "answerability": 0.30,
            "trust": 0.30,
            "rag_structure": 0.25,
            "schema": 0.15
        }
        
        inputs = {}
        weighted_sum = 0.0
        
        for criterion, weight in weights.items():
            if criterion in eval_results:
                score = eval_results[criterion].score_0to100
                inputs[criterion] = score
                weighted_sum += score * weight
            else:
                inputs[criterion] = 0
                weighted_sum += 0 * weight
        
        return CompositeScore(
            url=eval_results.get("answerability", {}).url or "",
            weights=weights,
            total_0to100=round(weighted_sum, 2),
            inputs=inputs,
            computed_at=datetime.now()
        )
    
    async def audit_single_url(self, url: str) -> AuditResult:
        """Audit a single URL through the complete pipeline.
        
        Args:
            url: URL to audit
            
        Returns:
            Complete audit result
        """
        try:
            # Step 1: Crawl the URL
            logger.info(f"Starting audit for {url}")
            page_snapshot = await self.crawl_manager.crawl_url(url)
            
            if page_snapshot.status == 0:
                return AuditResult(
                    url=url,
                    page_snapshot=page_snapshot,
                    answerability=None,
                    trust=None,
                    rag_structure=None,
                    schema_eval=None,
                    composite=None,
                    error="Failed to crawl URL"
                )
            
            # Step 2: Normalize content
            normalized_content = self.normalizer.normalize_page(
                page_snapshot.html, 
                page_snapshot.url
            )
            
            # Step 3: Run evaluations with comprehensive data
            eval_results = self.evaluator_client.evaluate_all_criteria(
                url=page_snapshot.url,
                html=page_snapshot.html,
                text=normalized_content['text_content'],
                page_snapshot=page_snapshot
            )
            
            # Step 4: Compute composite score
            composite = self.compute_composite_score(eval_results)
            
            # Step 5: Generate detailed recommendations (if enabled)
            recommendations = None
            if self.with_recommendations:
                recommendations = self.evaluator_client.evaluate_recommendations(
                    url=page_snapshot.url,
                    html=page_snapshot.html,
                    text=normalized_content['text_content'],
                    evals=eval_results,
                    page_snapshot=page_snapshot
                )
            
            logger.info(f"Completed audit for {url} - Composite score: {composite.total_0to100}")
            
            return AuditResult(
                url=url,
                page_snapshot=page_snapshot,
                answerability=eval_results["answerability"],
                trust=eval_results["trust"],
                rag_structure=eval_results["rag_structure"],
                schema_eval=eval_results["schema"],
                composite=composite,
                recommendations=recommendations,
                error=None
            )
            
        except Exception as e:
            logger.error(f"Audit failed for {url}: {e}")
            return AuditResult(
                url=url,
                page_snapshot=None,
                answerability=None,
                trust=None,
                rag_structure=None,
                schema_eval=None,
                composite=None,
                error=str(e)
            )
    
    async def audit_urls(self, urls: List[str]) -> List[AuditResult]:
        """Audit multiple URLs with concurrency control.
        
        Args:
            urls: List of URLs to audit
            
        Returns:
            List of audit results
        """
        # Create semaphore for global concurrency control
        semaphore = asyncio.Semaphore(self.max_concurrency)
        
        async def audit_with_limit(url: str) -> AuditResult:
            async with semaphore:
                return await self.audit_single_url(url)
        
        # Create tasks for all URLs
        tasks = [audit_with_limit(url) for url in urls]
        
        # Execute with progress tracking
        results = []
        for i, task in enumerate(asyncio.as_completed(tasks)):
            result = await task
            results.append(result)
            logger.info(f"Progress: {i+1}/{len(urls)} URLs audited")
        
        return results
    
    async def run_audit(self, urls_file: Path) -> List[AuditResult]:
        """Run complete audit pipeline.
        
        Args:
            urls_file: Path to JSON file containing URLs
            
        Returns:
            List of audit results
        """
        # Load URLs
        urls = self.load_urls(urls_file)
        
        if not urls:
            logger.warning("No valid URLs found")
            return []
        
        # Run audit
        logger.info(f"Starting audit of {len(urls)} URLs")
        results = await self.audit_urls(urls)
        
        # Log summary
        successful = [r for r in results if r.error is None]
        failed = [r for r in results if r.error is not None]
        
        logger.info(f"Audit completed: {len(successful)} successful, {len(failed)} failed")
        
        if successful:
            avg_score = sum(r.composite.total_0to100 for r in successful) / len(successful)
            logger.info(f"Average composite score: {avg_score:.2f}")
        
        return results
