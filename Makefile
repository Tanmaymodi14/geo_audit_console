# AI Search Auditor Makefile

.PHONY: install test clean run-sample help

# Default target
help:
	@echo "AI Search Auditor - Available commands:"
	@echo ""
	@echo "  install      Install dependencies"
	@echo "  test         Run installation test"
	@echo "  run-sample   Run audit on sample URLs"
	@echo "  clean        Clean cache and output directories"
	@echo "  help         Show this help message"

# Install dependencies
install:
	pip install -r requirements.txt
	pip install -e .

# Run installation test
test:
	python test_installation.py

# Run audit on sample URLs (requires OPENAI_API_KEY)
run-sample:
	@if [ -z "$$OPENAI_API_KEY" ]; then \
		echo "Error: OPENAI_API_KEY environment variable not set"; \
		echo "Please set your OpenAI API key:"; \
		echo "export OPENAI_API_KEY=your_api_key_here"; \
		exit 1; \
	fi
	ai-audit run --urls sample_urls.json --verbose

# Clean cache and output directories
clean:
	rm -rf cache/ out/
	@echo "Cleaned cache and output directories"

# Development setup
dev-setup: install test
	@echo "Development setup complete!"
	@echo "Next steps:"
	@echo "1. Set your OpenAI API key: export OPENAI_API_KEY=your_key"
	@echo "2. Run sample audit: make run-sample"
	@echo "3. Or run your own URLs: ai-audit run --urls your_urls.json"

