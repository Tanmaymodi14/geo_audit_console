# AI Search Readiness Auditor

A comprehensive tool to evaluate websites for AI search optimization using Crawl4AI and LLM evaluators. This tool assesses websites across four key criteria that determine how well they'll perform in AI search engines like Perplexity, Gemini, and ChatGPT.

## Features

- **Comprehensive Evaluation**: Assesses websites across 4 key criteria:
  - **Answerability**: Clear summaries, question-shaped headings, structured comparisons
  - **Trust & Provenance**: Author credentials, citations, organization identity
  - **RAG-Friendly Structure**: Semantic HTML, stable anchors, text-first data
  - **Schema/JSON-LD**: Structured data markup for better AI understanding

- **Intelligent Crawling**: Uses Crawl4AI with smart JS rendering detection
- **Caching**: Efficient caching to avoid re-crawling unchanged content
- **Concurrent Processing**: Configurable concurrency for faster audits
- **Multiple Output Formats**: JSONL, CSV summaries, and detailed reports
- **Robots Compliance**: Respects robots.txt and implements polite crawling

### Crawl4AI Integration

- Uses `crawl4ai.AsyncWebCrawler` when available to fetch HTML and extract:
  - readability text, raw text, markdown
  - Open Graph, Twitter, canonical, language, robots, viewport
  - JSON-LD, microdata, RDFa
  - links, images, tables, lists, headings
  - content metrics (word count, reading time, etc.) and accessibility stats
- Saves these enrichments into `PageSnapshot` and a dedicated file `out/crawl4ai_extractions.jsonl`.
- If Crawl4AI is unavailable (e.g., Python 3.9), the system gracefully uses the built-in crawler.

## Installation

1. **Clone or download the project**
2. **Install dependencies**:
   ```bash
   pip install -r requirements.txt
   ```

> Note: Crawl4AI requires Python 3.10+. On Python 3.9 the tool will run with the built-in crawler and skip Crawl4AI-only extras.

3. **Set up environment variables**:
   ```bash
   cp env.example .env
   # Edit .env and add your OpenAI API key
   export OPENAI_API_KEY=your_api_key_here
   ```

## Quick Start

1. **Prepare your URLs** in JSON format:
   ```json
   {
     "urls": [
       "https://example.com/page1",
       "https://example.com/page2"
     ]
   }
   ```

2. **Run the audit**:
   ```bash
   # Built-in crawler (works on Python 3.9+)
   ai-audit run --urls sample_urls.json

   # Crawl4AI (Python 3.10+). Adds richer extraction and separate output file
   ai-audit run --urls sample_urls.json --use-crawl4ai --crawl4ai-mode auto
   ```

3. **View results** in the `out/` directory:
   - `ai_search_audit.jsonl` - Complete results
   - `ai_search_audit_summary.csv` - Key metrics
   - `ai_search_audit_detailed.csv` - All subscores
   - `ai_search_audit_fixes.md` - Prioritized fixes report
 - `crawl4ai_extractions.jsonl` - Crawl4AI-only enrichments (written when Crawl4AI is used)

## Usage

### Basic Usage

```bash
# Run audit with default settings
ai-audit run --urls urls.json

# Specify output directory
ai-audit run --urls urls.json --out results/

# Increase concurrency for faster processing
ai-audit run --urls urls.json --concurrency 10
```

### Advanced Options

```bash
# Custom cache and JS rendering policies
ai-audit run --urls urls.json \
  --cache read_only \
  --js-policy auto \
  --ua "MyBot/1.0 (+contact@example.com)"

# Use different OpenAI model
ai-audit run --urls urls.json --model gpt-4

# Enable Crawl4AI (Python 3.10+) and pick extraction mode
ai-audit run --urls urls.json --use-crawl4ai --crawl4ai-mode auto  # auto|readability|raw

# Verbose logging
ai-audit run --urls urls.json --verbose --log-level DEBUG
```

### Validate URLs File

```bash
# Check if your URLs file is properly formatted
ai-audit validate --urls urls.json
```

## Configuration

### Environment Variables

- `OPENAI_API_KEY` (required): Your OpenAI API key
- `OPENAI_MODEL` (optional): Model to use (default: gpt-4o-mini)
- `USER_AGENT` (optional): Custom user agent string
- `CACHE_TTL` (optional): Cache time-to-live in seconds
- `MAX_CONCURRENCY` (optional): Default concurrency limit

### Command Line Options

| Option | Description | Default |
|--------|-------------|---------|
| `--urls` | Path to JSON file with URLs | Required |
| `--out` | Output directory | `out/` |
| `--cache-dir` | Cache directory | `cache/` |
| `--concurrency` | Max concurrent requests | `5` |
| `--ua` | User agent string | `AI-AuditBot/0.1` |
| `--respect-robots` | Respect robots.txt | `True` |
| `--cache` | Cache mode | `enabled` |
| `--js-policy` | JS rendering policy | `auto` |
| `--model` | OpenAI model | `gpt-4o-mini` |
| `--log-level` | Logging level | `INFO` |
| `--verbose` | Verbose output | `False` |

### Cache Modes

- `enabled`: Full caching (read and write)
- `read_only`: Only read from cache
- `write_only`: Only write to cache
- `bypass`: Skip cache entirely

### JS Rendering Policies

- `auto`: Server HTML first, JS if content is sparse
- `off`: Never use JS rendering
- `on`: Always use JS rendering

### Crawl4AI Options

- `--use-crawl4ai/--no-use-crawl4ai`: Enable/disable Crawl4AI backend (default: enabled)
- `--crawl4ai-mode [auto|readability|raw]`: Choose preferred text source
  - `auto`: `readability_text` if present, otherwise `text`
  - `readability`: force readability extraction
  - `raw`: force raw plain text

If Crawl4AI cannot be imported or initialized (e.g., Python 3.9), the run continues with the built-in crawler and logs a warning in `out/logs/audit.log`.

## Understanding Results

### Composite Score

The composite score (0-100) combines all four criteria with weights:
- Answerability: 30%
- Trust & Provenance: 30%
- RAG-Friendly Structure: 25%
- Schema/JSON-LD: 15%

### Score Interpretation

- **80-100**: Excellent - Ready for AI search
- **60-79**: Good - Minor improvements needed
- **40-59**: Fair - Several areas need work
- **0-39**: Poor - Major improvements required

### Output Files

1. **JSONL** (`ai_search_audit.jsonl`): Complete results with all evidence and fixes
2. **CSV Summary** (`ai_search_audit_summary.csv`): Key metrics for dashboarding
3. **Detailed CSV** (`ai_search_audit_detailed.csv`): All subscores and evidence counts
4. **Fixes Report** (`ai_search_audit_fixes.md`): Prioritized fixes by URL
5. **Crawl4AI Extractions** (`crawl4ai_extractions.jsonl`): Per-URL rich extraction only when Crawl4AI is used

## Examples

### Sample URLs File

```json
{
  "urls": [
    "https://www.bayer.com/en/sustainability/",
    "https://www.perplexity.ai/search/can-repatha-cause-hair-loss",
    "https://www.mayoclinic.org/drugs-supplements/evolocumab-subcutaneous-route/description/drg-20166711"
  ]
}
```

### Running with Sample Data

```bash
# Use the included sample URLs
ai-audit run --urls sample_urls.json --verbose

# Check results
ls out/
cat out/ai_search_audit_summary.csv
```

## Troubleshooting

### Common Issues

1. **"OPENAI_API_KEY not set"**
   - Set your API key: `export OPENAI_API_KEY=your_key`

2. **"Invalid JSON response from LLM"**
   - Usually temporary; the tool will retry automatically
   - Check your API key and model availability

3. **"Failed to crawl URL"**
   - Check if the URL is accessible
   - Verify robots.txt allows crawling
   - Try with `--js-policy on` for client-rendered sites

4. **High memory usage**
   - Reduce concurrency: `--concurrency 3`
   - Use cache bypass for fresh crawls: `--cache bypass`

### Debug Mode

```bash
# Enable detailed logging
ai-audit run --urls urls.json --verbose --log-level DEBUG

# Check logs
tail -f out/logs/audit.log
```

## How It Works (High-Level)

1. `src/audit/crawl.py` fetches each URL.
   - If `--use-crawl4ai` and Crawl4AI is available (Python 3.10+), uses `AsyncWebCrawler` and stores rich fields (`text`, `markdown`, social/meta tags, JSON-LD, etc.) into `PageSnapshot`.
   - Otherwise uses the built-in crawler with robust headers, caching, and extraction.
2. `src/audit/evaluators.py` runs 4 evaluators in parallel (Answerability, Trust, RAG-Structure, Schema) and optionally a 5th Recommendations agent.
3. `src/audit/outputs.py` writes JSONL, CSVs, a fixes report, and (when used) `crawl4ai_extractions.jsonl` containing Crawl4AI enrichments.
4. `src/audit/cli.py` orchestrates CLI options, logging, and output generation.

### Python 3.9 vs 3.10+

- Python 3.10+ enables Crawl4AI. You’ll see `render_mode: "crawl4ai"` in JSONL and a populated `crawl4ai_extractions.jsonl`.
- Python 3.9 runs without Crawl4AI. You’ll see warnings in `out/logs/audit.log`, and `render_mode` will reflect the built-in path.

## Development

### Project Structure

```
src/audit/
├── __init__.py
├── cli.py              # Command-line interface
├── crawl.py            # Crawl4AI wrapper
├── evaluators.py       # LLM evaluation client
├── normalize.py        # Content normalization
├── outputs.py          # Output writing utilities
├── pipeline.py         # Main orchestration
├── schemas.py          # Data models
└── logging_conf.py     # Logging configuration

prompts/                # Evaluation prompts
├── answerability.txt
├── trust.txt
├── rag_structure.txt
└── schema.txt
```

### Running Tests

```bash
# Install in development mode
pip install -e .

# Run tests (when implemented)
pytest tests/
```

## Contributing

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Add tests if applicable
5. Submit a pull request

## License

This project is licensed under the MIT License.

## Support

For issues and questions:
1. Check the troubleshooting section
2. Review the logs in `out/logs/`
3. Open an issue with detailed information

