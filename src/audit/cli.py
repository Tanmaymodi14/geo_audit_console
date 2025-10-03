"""Command-line interface for the AI Search Auditor."""

import os
import sys
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn
from rich.table import Table

from .logging_conf import setup_logging
from .outputs import OutputWriter
from .pipeline import AuditPipeline

# Initialize Typer app
app = typer.Typer(
    name="ai-audit",
    help="AI Search Readiness Auditor - Evaluate websites for AI search optimization",
    no_args_is_help=True
)

console = Console()


@app.command()
def run(
    urls: Path = typer.Option(
        Path("test_urls_final.json"), 
        "--urls", 
        "-u",
        help="Path to JSON file containing URLs to audit"
    ),
    output_dir: Path = typer.Option(
        Path("out"),
        "--out", 
        "-o",
        help="Output directory for results"
    ),
    cache_dir: Path = typer.Option(
        Path("cache"),
        "--cache-dir",
        help="Directory for Crawl4AI cache"
    ),
    concurrency: int = typer.Option(
        5,
        "--concurrency",
        "-c",
        help="Maximum concurrent requests"
    ),
    user_agent: str = typer.Option(
        "AI-AuditBot/0.1 (+contact@example.com)",
        "--ua",
        help="User agent string for requests"
    ),
    respect_robots: bool = typer.Option(
        True,
        "--respect-robots/--ignore-robots",
        help="Whether to respect robots.txt"
    ),
    bypass_robots: bool = typer.Option(
        False,
        "--bypass-robots",
        help="Bypass robots.txt checking (for testing only)"
    ),
    cache_mode: str = typer.Option(
        "enabled",
        "--cache",
        help="Cache mode: enabled, read_only, write_only, bypass"
    ),
    js_policy: str = typer.Option(
        "auto",
        "--js-policy",
        help="JS rendering policy: auto, off, on"
    ),
    openai_model: str = typer.Option(
        "gpt-4o-mini",
        "--model",
        help="OpenAI model to use"
    ),
    max_context_chars: int = typer.Option(
        500000,
        "--max-context",
        help="Maximum characters to send to LLM (default: 500k)"
    ),
    allow_truncation: bool = typer.Option(
        False,
        "--allow-truncation/--no-allow-truncation",
        help="Allow input truncation when content exceeds model context (default: disabled)"
    ),
    with_recommendations: bool = typer.Option(
        True,
        "--with-recommendations/--no-recommendations",
        help="Generate detailed recommendations (default: enabled)"
    ),
    use_crawl4ai: bool = typer.Option(
        True,
        "--use-crawl4ai/--no-use-crawl4ai",
        help="Use Crawl4AI backend for crawling (if installed)"
    ),
    crawl4ai_mode: str = typer.Option(
        "auto",
        "--crawl4ai-mode",
        help="Crawl4AI extraction mode: auto|readability|raw"
    ),
    log_level: str = typer.Option(
        "INFO",
        "--log-level",
        help="Logging level: DEBUG, INFO, WARNING, ERROR"
    ),
    verbose: bool = typer.Option(
        False,
        "--verbose",
        "-v",
        help="Enable verbose output"
    )
):
    """Run AI search readiness audit on a list of URLs."""
    
    # Validate inputs
    if not urls.exists():
        console.print(f"[red]Error: URLs file not found: {urls}[/red]")
        sys.exit(1)
    
    if cache_mode not in ["enabled", "read_only", "write_only", "bypass"]:
        console.print(f"[red]Error: Invalid cache mode: {cache_mode}[/red]")
        sys.exit(1)
    
    if js_policy not in ["auto", "off", "on"]:
        console.print(f"[red]Error: Invalid JS policy: {js_policy}[/red]")
        sys.exit(1)
    
    # Check for OpenAI API key
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        console.print("[red]Error: OPENAI_API_KEY environment variable not set[/red]")
        console.print("Please set your OpenAI API key:")
        console.print("export OPENAI_API_KEY=your_api_key_here")
        sys.exit(1)
    
    # Setup logging
    setup_logging(
        log_level=log_level,
        log_dir=output_dir / "logs",
        log_to_console=verbose
    )
    
    # Initialize pipeline
    try:
        pipeline = AuditPipeline(
            cache_dir=cache_dir,
            output_dir=output_dir,
            user_agent=user_agent,
            respect_robots=respect_robots,
            cache_mode=cache_mode,
            js_policy=js_policy,
            max_concurrency=concurrency,
            bypass_robots=bypass_robots,
            openai_api_key=api_key,
            openai_model=openai_model,
            max_context_chars=max_context_chars,
            allow_truncation=allow_truncation,
            with_recommendations=with_recommendations,
            use_crawl4ai=use_crawl4ai,
            crawl4ai_mode=crawl4ai_mode
        )
    except Exception as e:
        console.print(f"[red]Error initializing pipeline: {e}[/red]")
        sys.exit(1)
    
    # Run audit
    console.print(f"[bold blue]Starting AI Search Readiness Audit[/bold blue]")
    console.print(f"URLs file: {urls}")
    console.print(f"Output directory: {output_dir}")
    console.print(f"Concurrency: {concurrency}")
    console.print(f"Cache mode: {cache_mode}")
    console.print(f"JS policy: {js_policy}")
    console.print()
    
    try:
        import asyncio
        
        # Run the audit
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            console=console
        ) as progress:
            task = progress.add_task("Running audit...", total=None)
            
            results = asyncio.run(pipeline.run_audit(urls))
        
        # Write outputs
        output_writer = OutputWriter(output_dir)
        
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            console=console
        ) as progress:
            task = progress.add_task("Writing outputs...", total=4)
            
            progress.update(task, description="Writing JSONL...")
            jsonl_path = output_writer.write_jsonl(results)
            
            progress.update(task, description="Writing CSV summary...")
            csv_path = output_writer.write_csv_summary(results)
            
            progress.update(task, description="Writing detailed CSV...")
            detailed_csv_path = output_writer.write_detailed_csv(results)
            
            progress.update(task, description="Writing fixes report...")
            fixes_path = output_writer.write_fixes_report(results)
            
            # Write Crawl4AI extractions if any URLs used Crawl4AI
            crawl4ai_results = [r for r in results if r.page_snapshot and r.page_snapshot.render_mode == "crawl4ai"]
            if crawl4ai_results:
                progress.update(task, description="Writing Crawl4AI extractions...")
                crawl4ai_path = output_writer.write_crawl4ai_extractions(results)
        
        # Display results summary
        console.print()
        console.print("[bold green]Audit completed successfully![/bold green]")
        console.print()
        
        # Results table
        successful = [r for r in results if r.error is None]
        failed = [r for r in results if r.error is not None]
        
        table = Table(title="Audit Results Summary")
        table.add_column("Metric", style="cyan")
        table.add_column("Value", style="magenta")
        
        table.add_row("Total URLs", str(len(results)))
        table.add_row("Successful", str(len(successful)))
        table.add_row("Failed", str(len(failed)))
        
        if successful:
            avg_score = sum(r.composite.total_0to100 for r in successful) / len(successful)
            table.add_row("Average Score", f"{avg_score:.2f}/100")
            
            # Score distribution
            excellent = len([r for r in successful if r.composite.total_0to100 >= 80])
            good = len([r for r in successful if 60 <= r.composite.total_0to100 < 80])
            needs_work = len([r for r in successful if r.composite.total_0to100 < 60])
            
            table.add_row("Excellent (80+)", str(excellent))
            table.add_row("Good (60-79)", str(good))
            table.add_row("Needs Work (<60)", str(needs_work))
        
        console.print(table)
        console.print()
        
        # Output files
        console.print("[bold blue]Output Files:[/bold blue]")
        console.print(f"• JSONL results: {jsonl_path}")
        console.print(f"• CSV summary: {csv_path}")
        console.print(f"• Detailed CSV: {detailed_csv_path}")
        console.print(f"• Fixes report: {fixes_path}")
        
        if failed:
            console.print()
            console.print(f"[yellow]Warning: {len(failed)} URLs failed to audit. Check logs for details.[/yellow]")
        
    except KeyboardInterrupt:
        console.print("\n[yellow]Audit interrupted by user[/yellow]")
        sys.exit(1)
    except Exception as e:
        console.print(f"[red]Error running audit: {e}[/red]")
        if verbose:
            import traceback
            console.print(traceback.format_exc())
        sys.exit(1)


@app.command()
def validate(
    urls: Path = typer.Option(
        ...,
        "--urls",
        "-u", 
        help="Path to JSON file to validate"
    )
):
    """Validate a URLs JSON file format."""
    
    if not urls.exists():
        console.print(f"[red]Error: File not found: {urls}[/red]")
        sys.exit(1)
    
    try:
        import json
        with open(urls, 'r', encoding='utf-8') as f:
            data = json.load(f)
        
        if isinstance(data, dict) and 'urls' in data:
            urls_list = data['urls']
        elif isinstance(data, list):
            urls_list = data
        else:
            console.print("[red]Error: Invalid format. Expected {'urls': [...]} or [...]}[/red]")
            sys.exit(1)
        
        # Validate URLs
        valid_urls = []
        invalid_urls = []
        
        for url in urls_list:
            if isinstance(url, str) and url.startswith(('http://', 'https://')):
                valid_urls.append(url)
            else:
                invalid_urls.append(url)
        
        console.print(f"[green]✓ Found {len(valid_urls)} valid URLs[/green]")
        
        if invalid_urls:
            console.print(f"[yellow]⚠ Found {len(invalid_urls)} invalid URLs:[/yellow]")
            for url in invalid_urls:
                console.print(f"  • {url}")
        
        console.print(f"\n[bold blue]File validation complete![/bold blue]")
        
    except json.JSONDecodeError as e:
        console.print(f"[red]Error: Invalid JSON - {e}[/red]")
        sys.exit(1)
    except Exception as e:
        console.print(f"[red]Error: {e}[/red]")
        sys.exit(1)


if __name__ == "__main__":
    app()

