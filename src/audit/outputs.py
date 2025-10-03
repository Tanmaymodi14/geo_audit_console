"""Output writing utilities for audit results."""

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import List

import pandas as pd

from .schemas import AuditResult

logger = logging.getLogger(__name__)


class OutputWriter:
    """Handles writing audit results to various output formats."""
    
    def __init__(self, output_dir: Path):
        """Initialize the output writer.
        
        Args:
            output_dir: Directory to write output files
        """
        self.output_dir = output_dir
        self.output_dir.mkdir(parents=True, exist_ok=True)
    
    def write_jsonl(self, results: List[AuditResult], filename: str = "ai_search_audit.jsonl") -> Path:
        """Write results to JSONL format.
        
        Args:
            results: List of audit results
            filename: Output filename
            
        Returns:
            Path to written file
        """
        output_path = self.output_dir / filename
        
        with open(output_path, 'w', encoding='utf-8') as f:
            for result in results:
                # Convert to dict for JSON serialization
                result_dict = self._result_to_dict(result)
                f.write(json.dumps(result_dict, default=str) + '\n')
        
        logger.info(f"Wrote {len(results)} results to {output_path}")
        return output_path
    
    def write_csv_summary(self, results: List[AuditResult], filename: str = "ai_search_audit_summary.csv") -> Path:
        """Write summary CSV with key metrics.
        
        Args:
            results: List of audit results
            filename: Output filename
            
        Returns:
            Path to written file
        """
        output_path = self.output_dir / filename
        
        # Prepare data for CSV
        csv_data = []
        for result in results:
            if result.error:
                csv_data.append({
                    'url': result.url,
                    'status': 'error',
                    'error': result.error,
                    'composite_0to100': None,
                    'answerability': None,
                    'trust': None,
                    'rag_structure': None,
                    'schema': None,
                    'render_mode': None,
                    'cache_hit': None,
                    'html_size': None,
                    'text_size': None
                })
            else:
                csv_data.append({
                    'url': result.url,
                    'status': 'success',
                    'error': None,
                    'composite_0to100': result.composite.total_0to100 if result.composite else None,
                    'answerability': result.answerability.score_0to100 if result.answerability else None,
                    'trust': result.trust.score_0to100 if result.trust else None,
                    'rag_structure': result.rag_structure.score_0to100 if result.rag_structure else None,
                    'schema': result.schema_eval.score_0to100 if result.schema_eval else None,
                    'render_mode': result.page_snapshot.render_mode if result.page_snapshot else None,
                    'cache_hit': result.page_snapshot.cache_hit if result.page_snapshot else None,
                    'html_size': len(result.page_snapshot.html) if result.page_snapshot else None,
                    'text_size': len(result.page_snapshot.text) if result.page_snapshot else None
                })
        
        # Write CSV
        df = pd.DataFrame(csv_data)
        df.to_csv(output_path, index=False)
        
        logger.info(f"Wrote summary CSV to {output_path}")
        return output_path
    
    def write_detailed_csv(self, results: List[AuditResult], filename: str = "ai_search_audit_detailed.csv") -> Path:
        """Write detailed CSV with all subscores and evidence.
        
        Args:
            results: List of audit results
            filename: Output filename
            
        Returns:
            Path to written file
        """
        output_path = self.output_dir / filename
        
        # Prepare detailed data
        detailed_data = []
        for result in results:
            if result.error:
                continue  # Skip failed results for detailed CSV
            
            base_data = {
                'url': result.url,
                'composite_0to100': result.composite.total_0to100 if result.composite else None,
                'render_mode': result.page_snapshot.render_mode if result.page_snapshot else None,
                'cache_hit': result.page_snapshot.cache_hit if result.page_snapshot else None,
                'html_size': len(result.page_snapshot.html) if result.page_snapshot else None,
                'text_size': len(result.page_snapshot.text) if result.page_snapshot else None
            }
            
            # Add individual criterion scores and subscores
            criterion_map = {
                'answerability': 'answerability',
                'trust': 'trust', 
                'rag_structure': 'rag_structure',
                'schema': 'schema_eval'  # Map schema to schema_eval field
            }
            
            for criterion, field_name in criterion_map.items():
                eval_result = getattr(result, field_name)
                if eval_result:
                    base_data[f'{criterion}_score'] = eval_result.score_0to100
                    base_data[f'{criterion}_score_5'] = eval_result.score_0to5
                    
                    # Add subscores
                    for subscore_name, subscore_value in eval_result.subscores.items():
                        base_data[f'{criterion}_{subscore_name}'] = subscore_value
                    
                    # Add evidence counts
                    base_data[f'{criterion}_evidence_count'] = sum(len(evidence) for evidence in eval_result.evidence.values())
                    base_data[f'{criterion}_red_flags_count'] = len(eval_result.red_flags)
                    base_data[f'{criterion}_fixes_count'] = len(eval_result.top_fixes)
            
            # Add recommendations data
            if result.recommendations:
                base_data['recommendations_priority'] = result.recommendations.overall_priority
                base_data['recommendations_quick_wins_count'] = len(result.recommendations.quick_wins)
                base_data['recommendations_content_improvements_count'] = len(result.recommendations.content_improvements)
                base_data['recommendations_technical_improvements_count'] = len(result.recommendations.technical_improvements)
                base_data['recommendations_schema_improvements_count'] = len(result.recommendations.schema_improvements)
                base_data['recommendations_current_score'] = result.recommendations.ai_search_score_breakdown.current_score
                base_data['recommendations_potential_score'] = result.recommendations.ai_search_score_breakdown.potential_score
                base_data['recommendations_improvement_potential'] = result.recommendations.ai_search_score_breakdown.improvement_potential
                
                # Add top 3 quick wins
                for i, quick_win in enumerate(result.recommendations.quick_wins[:3]):
                    base_data[f'quick_win_{i+1}_title'] = quick_win.title
                    base_data[f'quick_win_{i+1}_effort'] = quick_win.effort
                    base_data[f'quick_win_{i+1}_priority'] = quick_win.priority
            else:
                # Add empty recommendation fields
                base_data['recommendations_priority'] = None
                base_data['recommendations_quick_wins_count'] = 0
                base_data['recommendations_content_improvements_count'] = 0
                base_data['recommendations_technical_improvements_count'] = 0
                base_data['recommendations_schema_improvements_count'] = 0
                base_data['recommendations_current_score'] = None
                base_data['recommendations_potential_score'] = None
                base_data['recommendations_improvement_potential'] = None
                for i in range(3):
                    base_data[f'quick_win_{i+1}_title'] = None
                    base_data[f'quick_win_{i+1}_effort'] = None
                    base_data[f'quick_win_{i+1}_priority'] = None
            
            detailed_data.append(base_data)
        
        # Write detailed CSV
        df = pd.DataFrame(detailed_data)
        df.to_csv(output_path, index=False)
        
        logger.info(f"Wrote detailed CSV to {output_path}")
        return output_path
    
    def write_crawl4ai_extractions(self, results: List[AuditResult], filename: str = "crawl4ai_extractions.jsonl") -> Path:
        """Write Crawl4AI extraction data to a separate JSONL file.
        
        Args:
            results: List of audit results
            filename: Output filename
            
        Returns:
            Path to written file
        """
        output_path = self.output_dir / filename
        
        with open(output_path, 'w', encoding='utf-8') as f:
            for result in results:
                if result.page_snapshot and result.page_snapshot.render_mode == "crawl4ai":
                    extraction_data = {
                        "url": result.url,
                        "final_url": result.page_snapshot.final_url,
                        "status": result.page_snapshot.status,
                        "crawl_timestamp": result.page_snapshot.fetched_at.isoformat(),
                        "render_mode": result.page_snapshot.render_mode,
                        
                        # Text content
                        "text": result.page_snapshot.text,
                        "readability_text": result.page_snapshot.readability_text,
                        "raw_text": result.page_snapshot.raw_text,
                        "markdown": result.page_snapshot.markdown,
                        
                        # Screenshots and custom extractions
                        "screenshot_path": result.page_snapshot.screenshot_path,
                        "extracted_content": result.page_snapshot.extracted_content,
                        
                        # Crawl4AI metadata
                        "crawl4ai_metadata": result.page_snapshot.crawl4ai_metadata,
                        
                        # Basic page data
                        "title": result.page_snapshot.title,
                        "meta_description": result.page_snapshot.meta_description,
                        "meta_keywords": result.page_snapshot.meta_keywords,
                        "canonical_url": result.page_snapshot.canonical_url,
                        "language": result.page_snapshot.language,
                        
                        # Social media
                        "og_title": result.page_snapshot.og_title,
                        "og_description": result.page_snapshot.og_description,
                        "og_image": result.page_snapshot.og_image,
                        "twitter_title": result.page_snapshot.twitter_title,
                        "twitter_description": result.page_snapshot.twitter_description,
                        
                        # Structured data
                        "json_ld": result.page_snapshot.json_ld,
                        "microdata": result.page_snapshot.microdata,
                        "rdfa": result.page_snapshot.rdfa,
                        
                        # Content analysis
                        "headings": result.page_snapshot.headings,
                        "links": result.page_snapshot.links,
                        "images": result.page_snapshot.images,
                        "tables": result.page_snapshot.tables,
                        "lists": result.page_snapshot.lists,
                        
                        # Metrics
                        "word_count": result.page_snapshot.word_count,
                        "reading_time": result.page_snapshot.reading_time,
                        "paragraph_count": result.page_snapshot.paragraph_count,
                        "sentence_count": result.page_snapshot.sentence_count,
                        "content_size": result.page_snapshot.content_size,
                        "image_count": result.page_snapshot.image_count,
                        "script_count": result.page_snapshot.script_count,
                        "stylesheet_count": result.page_snapshot.stylesheet_count,
                        "load_time": result.page_snapshot.load_time,
                        
                        # Accessibility
                        "images_without_alt": result.page_snapshot.images_without_alt,
                        "links_without_text": result.page_snapshot.links_without_text,
                        "heading_structure_score": result.page_snapshot.heading_structure_score
                    }
                    
                    f.write(json.dumps(extraction_data, ensure_ascii=False) + '\n')
        
        logger.info(f"Wrote Crawl4AI extractions to {output_path}")
        return output_path

    def write_fixes_report(self, results: List[AuditResult], filename: str = "ai_search_audit_fixes.md") -> Path:
        """Write a markdown report with prioritized fixes.
        
        Args:
            results: List of audit results
            filename: Output filename
            
        Returns:
            Path to written file
        """
        output_path = self.output_dir / filename
        
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write("# AI Search Readiness Audit - Fixes Report\n\n")
            f.write(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n")
            
            # Summary statistics
            successful = [r for r in results if r.error is None]
            failed = [r for r in results if r.error is not None]
            
            f.write("## Summary\n\n")
            f.write(f"- **Total URLs audited**: {len(results)}\n")
            f.write(f"- **Successful audits**: {len(successful)}\n")
            f.write(f"- **Failed audits**: {len(failed)}\n")
            
            if successful:
                avg_score = sum(r.composite.total_0to100 for r in successful) / len(successful)
                f.write(f"- **Average composite score**: {avg_score:.2f}/100\n")
            
            f.write("\n## Prioritized Fixes by URL\n\n")
            
            # Sort by composite score (lowest first for most urgent fixes)
            successful_sorted = sorted(successful, key=lambda x: x.composite.total_0to100)
            
            for result in successful_sorted:
                f.write(f"### {result.url}\n")
                f.write(f"**Composite Score**: {result.composite.total_0to100}/100\n\n")
                
                # Add detailed recommendations FIRST (prioritized)
                if result.recommendations:
                    f.write("**Detailed Recommendations**:\n\n")
                    
                    # Quick Wins
                    if result.recommendations.quick_wins:
                        f.write("#### Quick Wins\n")
                        for i, quick_win in enumerate(result.recommendations.quick_wins[:5], 1):
                            f.write(f"{i}. **{quick_win.title}** (Effort: {quick_win.effort}, Priority: {quick_win.priority})\n")
                            f.write(f"   - {quick_win.description}\n")
                            f.write(f"   - Implementation: {quick_win.implementation}\n")
                            f.write(f"   - Example: {quick_win.example}\n")
                            f.write(f"   - Impact: {quick_win.impact}\n\n")
                    
                    # Content Improvements
                    if result.recommendations.content_improvements:
                        f.write("#### Content Improvements\n")
                        for i, improvement in enumerate(result.recommendations.content_improvements[:3], 1):
                            f.write(f"{i}. **{improvement.title}** (Effort: {improvement.effort})\n")
                            f.write(f"   - {improvement.description}\n")
                            f.write(f"   - Implementation: {improvement.implementation}\n\n")
                    
                    # Technical Improvements
                    if result.recommendations.technical_improvements:
                        f.write("#### Technical Improvements\n")
                        for i, improvement in enumerate(result.recommendations.technical_improvements[:3], 1):
                            f.write(f"{i}. **{improvement.title}** (Effort: {improvement.effort})\n")
                            f.write(f"   - {improvement.description}\n")
                            f.write(f"   - Implementation: {improvement.implementation}\n\n")
                    
                    # Schema Improvements
                    if result.recommendations.schema_improvements:
                        f.write("#### Schema Improvements\n")
                        for i, improvement in enumerate(result.recommendations.schema_improvements[:3], 1):
                            f.write(f"{i}. **{improvement.title}** (Effort: {improvement.effort})\n")
                            f.write(f"   - {improvement.description}\n")
                            f.write(f"   - Implementation: {improvement.implementation}\n\n")
                    # AI Search Score Analysis
                    score_breakdown = result.recommendations.ai_search_score_breakdown
                    f.write("#### AI Search Score Analysis\n")
                    f.write(f"- **Current Score**: {score_breakdown.current_score}/100\n")
                    f.write(f"- **Potential Score**: {score_breakdown.potential_score}/100\n")
                    f.write(f"- **Improvement Potential**: {score_breakdown.improvement_potential}\n")
                    
                    if score_breakdown.key_blockers:
                        f.write("- **Key Blockers**:\n")
                        for blocker in score_breakdown.key_blockers:
                            f.write(f"  - {blocker}\n")
                    
                    if score_breakdown.biggest_opportunities:
                        f.write("- **Biggest Opportunities**:\n")
                        for opportunity in score_breakdown.biggest_opportunities:
                            f.write(f"  - {opportunity}\n")
                
                # Collect agent fixes AFTER recommendations and filter overly generic ones
                def _is_generic_fix(text: str) -> bool:
                    t = (text or "").lower()
                    return (
                        "tl;dr" in t or
                        "2–4 sentence" in t or
                        "2-4 sentence" in t or
                        "improve content" in t
                    )

                all_fixes = []
                criterion_map = {
                    'answerability': 'answerability',
                    'trust': 'trust', 
                    'rag_structure': 'rag_structure',
                    'schema': 'schema_eval'
                }
                for criterion, field_name in criterion_map.items():
                    eval_result = getattr(result, field_name)
                    if eval_result and eval_result.top_fixes:
                        for fix in eval_result.top_fixes:
                            if not _is_generic_fix(fix):
                                all_fixes.append((criterion, fix))

                if all_fixes:
                    f.write("\n**Agent Fixes (filtered)**:\n")
                    for i, (criterion, fix) in enumerate(all_fixes[:10], 1):
                        f.write(f"{i}. **{criterion.title()}**: {fix}\n")

                f.write("\n---\n\n")
            
            # Failed audits
            if failed:
                f.write("## Failed Audits\n\n")
                for result in failed:
                    f.write(f"- **{result.url}**: {result.error}\n")
        
        logger.info(f"Wrote fixes report to {output_path}")
        return output_path
    
    def _result_to_dict(self, result: AuditResult) -> dict:
        """Convert AuditResult to dictionary for JSON serialization."""
        return {
            'url': result.url,
            'page_snapshot': result.page_snapshot.dict() if result.page_snapshot else None,
            'answerability': result.answerability.dict() if result.answerability else None,
            'trust': result.trust.dict() if result.trust else None,
            'rag_structure': result.rag_structure.dict() if result.rag_structure else None,
            'schema': result.schema_eval.dict() if result.schema_eval else None,
            'composite': result.composite.dict() if result.composite else None,
            'recommendations': result.recommendations.dict() if result.recommendations else None,
            'error': result.error
        }
