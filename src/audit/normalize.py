"""Content normalization and extraction utilities."""

import json
import logging
from typing import Dict, List, Optional, Tuple
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Comment

logger = logging.getLogger(__name__)


class ContentNormalizer:
    """Normalizes and extracts structured content from HTML."""
    
    def __init__(self):
        """Initialize the content normalizer."""
        self.soup = None
    
    def normalize_page(self, html: str, base_url: str) -> Dict[str, any]:
        """Normalize and extract content from HTML.
        
        Args:
            html: Raw HTML content
            base_url: Base URL for resolving relative links
            
        Returns:
            Dictionary with normalized content sections
        """
        self.soup = BeautifulSoup(html, 'lxml')
        
        return {
            'head_content': self._extract_head_content(),
            'main_content': self._extract_main_content(),
            'json_ld_blocks': self._extract_json_ld_blocks(),
            'semantic_structure': self._analyze_semantic_structure(),
            'text_content': self._extract_readable_text(),
            'dom_stats': self._compute_dom_stats()
        }
    
    def _extract_head_content(self) -> Dict[str, str]:
        """Extract content from <head> section."""
        head = self.soup.find('head')
        if not head:
            return {}
        
        head_content = {}
        
        # Extract meta tags
        for meta in head.find_all('meta'):
            name = meta.get('name') or meta.get('property')
            content = meta.get('content')
            if name and content:
                head_content[f"meta_{name}"] = content
        
        # Extract title
        title = head.find('title')
        if title:
            head_content['title'] = title.get_text().strip()
        
        # Extract canonical URL
        canonical = head.find('link', rel='canonical')
        if canonical:
            head_content['canonical'] = canonical.get('href')
        
        return head_content
    
    def _extract_main_content(self) -> str:
        """Extract main content area, prioritizing semantic elements."""
        # Try to find main content area
        main = self.soup.find('main')
        if main:
            return str(main)
        
        # Fallback to article
        article = self.soup.find('article')
        if article:
            return str(article)
        
        # Fallback to body
        body = self.soup.find('body')
        if body:
            return str(body)
        
        return str(self.soup)
    
    def _extract_json_ld_blocks(self) -> List[Dict]:
        """Extract and parse JSON-LD blocks."""
        json_ld_blocks = []
        
        for script in self.soup.find_all('script', type='application/ld+json'):
            try:
                content = script.string
                if content:
                    parsed = json.loads(content.strip())
                    json_ld_blocks.append(parsed)
            except (json.JSONDecodeError, AttributeError) as e:
                logger.warning(f"Failed to parse JSON-LD: {e}")
                continue
        
        return json_ld_blocks
    
    def _analyze_semantic_structure(self) -> Dict[str, any]:
        """Analyze semantic HTML structure."""
        structure = {
            'has_main': bool(self.soup.find('main')),
            'has_article': bool(self.soup.find('article')),
            'has_sections': len(self.soup.find_all('section')) > 0,
            'headings': self._extract_headings(),
            'lists': self._extract_lists(),
            'tables': self._extract_tables(),
            'images': self._extract_images(),
            'links': self._extract_links()
        }
        
        return structure
    
    def _extract_headings(self) -> List[Dict[str, str]]:
        """Extract heading hierarchy."""
        headings = []
        
        for level in range(1, 7):
            for heading in self.soup.find_all(f'h{level}'):
                headings.append({
                    'level': level,
                    'text': heading.get_text().strip(),
                    'id': heading.get('id', ''),
                    'tag': f'h{level}'
                })
        
        return headings
    
    def _extract_lists(self) -> List[Dict[str, any]]:
        """Extract list structures."""
        lists = []
        
        for list_elem in self.soup.find_all(['ul', 'ol']):
            items = []
            for item in list_elem.find_all('li'):
                items.append(item.get_text().strip())
            
            lists.append({
                'type': list_elem.name,
                'items': items,
                'count': len(items)
            })
        
        return lists
    
    def _extract_tables(self) -> List[Dict[str, any]]:
        """Extract table structures."""
        tables = []
        
        for table in self.soup.find_all('table'):
            # Extract headers
            headers = []
            thead = table.find('thead')
            if thead:
                for th in thead.find_all('th'):
                    headers.append(th.get_text().strip())
            
            # Extract rows
            rows = []
            tbody = table.find('tbody') or table
            for tr in tbody.find_all('tr'):
                row = []
                for td in tr.find_all(['td', 'th']):
                    row.append(td.get_text().strip())
                if row:
                    rows.append(row)
            
            tables.append({
                'headers': headers,
                'rows': rows,
                'row_count': len(rows),
                'has_caption': bool(table.find('caption'))
            })
        
        return tables
    
    def _extract_images(self) -> List[Dict[str, str]]:
        """Extract image information."""
        images = []
        
        for img in self.soup.find_all('img'):
            images.append({
                'src': img.get('src', ''),
                'alt': img.get('alt', ''),
                'title': img.get('title', ''),
                'has_alt': bool(img.get('alt')),
                'has_caption': bool(img.find_parent('figure'))
            })
        
        return images
    
    def _extract_links(self) -> List[Dict[str, str]]:
        """Extract link information."""
        links = []
        
        for link in self.soup.find_all('a', href=True):
            href = link.get('href')
            text = link.get_text().strip()
            
            # Skip empty or very short links
            if not text or len(text) < 3:
                continue
            
            links.append({
                'href': href,
                'text': text,
                'is_external': href.startswith(('http://', 'https://')),
                'is_internal': href.startswith('/') or not href.startswith(('http://', 'https://', 'mailto:', 'tel:'))
            })
        
        return links
    
    def _extract_readable_text(self) -> str:
        """Extract readable text content, removing boilerplate."""
        # Remove script and style elements
        for script in self.soup(["script", "style"]):
            script.decompose()
        
        # Remove comments
        comments = self.soup.find_all(string=lambda text: isinstance(text, Comment))
        for comment in comments:
            comment.extract()
        
        # Get text content
        text = self.soup.get_text()
        
        # Clean up whitespace
        lines = (line.strip() for line in text.splitlines())
        chunks = (phrase.strip() for line in lines for phrase in line.split("  "))
        text = ' '.join(chunk for chunk in chunks if chunk)
        
        return text
    
    def _compute_dom_stats(self) -> Dict[str, int]:
        """Compute DOM statistics for content analysis."""
        if not self.soup:
            return {}
        
        # Count various elements
        stats = {
            'total_elements': len(self.soup.find_all()),
            'heading_count': len(self.soup.find_all(['h1', 'h2', 'h3', 'h4', 'h5', 'h6'])),
            'paragraph_count': len(self.soup.find_all('p')),
            'list_count': len(self.soup.find_all(['ul', 'ol'])),
            'table_count': len(self.soup.find_all('table')),
            'image_count': len(self.soup.find_all('img')),
            'link_count': len(self.soup.find_all('a', href=True)),
            'form_count': len(self.soup.find_all('form')),
            'script_count': len(self.soup.find_all('script')),
            'style_count': len(self.soup.find_all('style'))
        }
        
        # Calculate content density
        main_content = self.soup.find('main') or self.soup.find('article') or self.soup.find('body')
        if main_content:
            main_elements = len(main_content.find_all())
            stats['main_content_ratio'] = main_elements / stats['total_elements'] if stats['total_elements'] > 0 else 0
        else:
            stats['main_content_ratio'] = 0
        
        return stats

