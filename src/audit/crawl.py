"""Real web crawler with robots compliance, caching, and content extraction."""

import asyncio
import hashlib
import logging
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Any
from urllib.parse import urlparse, urljoin
from urllib.robotparser import RobotFileParser

import aiohttp
import requests
from bs4 import BeautifulSoup

from .schemas import PageSnapshot

logger = logging.getLogger(__name__)


class CrawlManager:
    """Manages web crawling with robots compliance, caching, and optional Crawl4AI backend."""
    
    def __init__(
        self,
        cache_dir: Path = Path("cache"),
        user_agent: str = "AI-AuditBot/0.1 (+contact@example.com)",
        respect_robots: bool = True,
        cache_mode: str = "enabled",
        js_policy: str = "auto",
        max_concurrency: int = 5,
        bypass_robots: bool = False,
        use_crawl4ai: bool = False,
        crawl4ai_mode: str = "auto"  # auto|readability|raw
    ):
        """Initialize the crawl manager.
        
        Args:
            cache_dir: Directory for cache files
            user_agent: User agent string for requests
            respect_robots: Whether to respect robots.txt
            cache_mode: Cache mode (enabled, read_only, write_only, bypass)
            js_policy: JS rendering policy (auto, off, on) - not used in real crawler
            max_concurrency: Maximum concurrent requests
            bypass_robots: Whether to bypass robots.txt checking (for testing)
        """
        self.cache_dir = cache_dir
        self.user_agent = user_agent
        self.respect_robots = respect_robots
        self.cache_mode = cache_mode
        self.js_policy = js_policy
        self.max_concurrency = max_concurrency
        self.bypass_robots = bypass_robots
        self.use_crawl4ai = use_crawl4ai
        self.crawl4ai_mode = crawl4ai_mode
        
        # Create cache directory
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        
        # Track domain concurrency and rate limiting
        self._domain_semaphores: Dict[str, asyncio.Semaphore] = {}
        self._domain_last_request: Dict[str, float] = {}
        
        # Session for connection pooling
        self._session: Optional[aiohttp.ClientSession] = None
        # Optional Crawl4AI availability flag
        self._crawl4ai_available = False
        try:
            import importlib
            importlib.import_module("crawl4ai")
            # Test if we can actually use Crawl4AI (Python 3.10+ required)
            from crawl4ai import AsyncWebCrawler
            self._crawl4ai_available = True
            logger.info("Crawl4AI detected and available")
        except Exception as e:
            if self.use_crawl4ai:
                logger.warning(f"Crawl4AI requested but not available: {e}. Falling back to built-in crawler.")
                self.use_crawl4ai = False
    
    def _get_domain_semaphore(self, url: str) -> asyncio.Semaphore:
        """Get or create a semaphore for domain-based rate limiting."""
        domain = urlparse(url).netloc
        if domain not in self._domain_semaphores:
            # Limit to 2 concurrent requests per domain
            self._domain_semaphores[domain] = asyncio.Semaphore(2)
        return self._domain_semaphores[domain]
    
    def _check_robots_txt(self, url: str) -> bool:
        """Check if URL is allowed by robots.txt."""
        if not self.respect_robots:
            return True
        
        try:
            parsed_url = urlparse(url)
            robots_url = f"{parsed_url.scheme}://{parsed_url.netloc}/robots.txt"
            
            rp = RobotFileParser()
            rp.set_url(robots_url)
            rp.read()
            
            return rp.can_fetch(self.user_agent, url)
        except Exception as e:
            logger.warning(f"Could not check robots.txt for {url}: {e}")
            return True  # Allow if we can't check
    
    def _get_cache_path(self, url: str) -> Path:
        """Get cache file path for URL."""
        url_hash = hashlib.sha256(url.encode()).hexdigest()[:16]
        return self.cache_dir / f"{url_hash}.json"
    
    def _load_from_cache(self, url: str) -> Optional[PageSnapshot]:
        """Load page from cache if available and valid."""
        if self.cache_mode in ["bypass", "write_only"]:
            return None
        
        cache_path = self._get_cache_path(url)
        if not cache_path.exists():
            return None
        
        try:
            import json
            with open(cache_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            
            # Check if cache is still valid (24 hours)
            cached_time = datetime.fromisoformat(data['fetched_at'])
            if (datetime.now() - cached_time).total_seconds() > 86400:
                return None
            
            return PageSnapshot(**data)
        except Exception as e:
            logger.warning(f"Could not load cache for {url}: {e}")
            return None
    
    def _save_to_cache(self, snapshot: PageSnapshot) -> None:
        """Save page to cache."""
        if self.cache_mode in ["bypass", "read_only"]:
            return
        
        try:
            cache_path = self._get_cache_path(snapshot.url)
            with open(cache_path, 'w', encoding='utf-8') as f:
                import json
                json.dump(snapshot.dict(), f, default=str, ensure_ascii=False)
        except Exception as e:
            logger.warning(f"Could not save cache for {snapshot.url}: {e}")
    
    async def _fetch_url(self, url: str) -> Tuple[str, int, Dict[str, str]]:
        """Fetch URL content using aiohttp with enhanced headers to bypass bot detection."""
        if not self._session:
            timeout = aiohttp.ClientTimeout(total=30)
            headers = {
                'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
                'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7',
                'Accept-Language': 'en-US,en;q=0.9',
                'Accept-Encoding': 'gzip, deflate, br',
                'Connection': 'keep-alive',
                'Upgrade-Insecure-Requests': '1',
                'Sec-Fetch-Dest': 'document',
                'Sec-Fetch-Mode': 'navigate',
                'Sec-Fetch-Site': 'none',
                'Sec-Fetch-User': '?1',
                'Cache-Control': 'max-age=0',
                'DNT': '1',
                'Sec-CH-UA': '"Not_A Brand";v="8", "Chromium";v="120", "Google Chrome";v="120"',
                'Sec-CH-UA-Mobile': '?0',
                'Sec-CH-UA-Platform': '"macOS"',
            }
            self._session = aiohttp.ClientSession(
                timeout=timeout,
                headers=headers
            )
        
        try:
            async with self._session.get(url) as response:
                html = await response.text()
                headers = dict(response.headers)
                return html, response.status, headers
        except aiohttp.ClientError as e:
            logger.error(f"Client error fetching {url}: {e}")
            raise
        except asyncio.TimeoutError as e:
            logger.error(f"Timeout fetching {url}: {e}")
            raise
        except Exception as e:
            logger.error(f"Unexpected error fetching {url}: {e}")
            raise
    
    async def _fetch_url_with_retry(self, url: str, max_retries: int = 3) -> Tuple[str, int, Dict[str, str]]:
        """Fetch URL with retry logic and exponential backoff."""
        for attempt in range(max_retries):
            try:
                return await self._fetch_url(url)
            except (aiohttp.ClientError, asyncio.TimeoutError) as e:
                if attempt == max_retries - 1:
                    logger.error(f"Failed to fetch {url} after {max_retries} attempts: {e}")
                    raise
                
                # Exponential backoff: 1s, 2s, 4s
                wait_time = 2 ** attempt
                logger.warning(f"Attempt {attempt + 1} failed for {url}: {e}. Retrying in {wait_time}s...")
                await asyncio.sleep(wait_time)
        
        # This should never be reached, but just in case
        raise Exception(f"Failed to fetch {url} after {max_retries} attempts")
    
    def _extract_comprehensive_data(self, html: str, url: str) -> Dict[str, Any]:
        """Extract comprehensive data from HTML for AI search analysis."""
        try:
            soup = BeautifulSoup(html, 'lxml')
            
            # Basic meta data
            title = soup.find('title')
            title_text = title.get_text().strip() if title else None
            
            meta_desc = soup.find('meta', attrs={'name': 'description'})
            meta_description = meta_desc.get('content', '').strip() if meta_desc else None
            
            meta_keywords = soup.find('meta', attrs={'name': 'keywords'})
            meta_keywords_text = meta_keywords.get('content', '').strip() if meta_keywords else None
            
            canonical = soup.find('link', attrs={'rel': 'canonical'})
            canonical_url = canonical.get('href') if canonical else None
            
            language = soup.find('html', attrs={'lang'})
            language_text = language.get('lang') if language else None
            
            charset = soup.find('meta', attrs={'charset': True})
            charset_text = charset.get('charset') if charset else None
            
            # Open Graph data
            og_data = {}
            for og_tag in soup.find_all('meta', attrs={'property': lambda x: x and x.startswith('og:')}):
                prop = og_tag.get('property', '').replace('og:', '')
                content = og_tag.get('content', '').strip()
                if prop and content:
                    og_data[prop] = content
            
            # Twitter Card data
            twitter_data = {}
            for twitter_tag in soup.find_all('meta', attrs={'name': lambda x: x and x.startswith('twitter:')}):
                name = twitter_tag.get('name', '').replace('twitter:', '')
                content = twitter_tag.get('content', '').strip()
                if name and content:
                    twitter_data[name] = content
            
            # Structured data extraction
            json_ld_data = []
            for script in soup.find_all('script', type='application/ld+json'):
                try:
                    import json
                    data = json.loads(script.string)
                    json_ld_data.append(data)
                except:
                    pass
            
            # Microdata extraction
            microdata = []
            for item in soup.find_all(attrs={'itemscope': True}):
                item_data = {}
                item_type = item.get('itemtype', '')
                if item_type:
                    item_data['@type'] = item_type
                
                for prop in item.find_all(attrs={'itemprop': True}):
                    prop_name = prop.get('itemprop')
                    prop_value = prop.get('content') or prop.get_text().strip()
                    if prop_name and prop_value:
                        item_data[prop_name] = prop_value
                
                if item_data:
                    microdata.append(item_data)
            
            # RDFa extraction (basic)
            rdfa_data = []
            for elem in soup.find_all(attrs={'typeof': True}):
                rdfa_item = {}
                rdfa_type = elem.get('typeof', '')
                if rdfa_type:
                    rdfa_item['@type'] = rdfa_type
                
                for prop in elem.find_all(attrs={'property': True}):
                    prop_name = prop.get('property')
                    prop_value = prop.get('content') or prop.get_text().strip()
                    if prop_name and prop_value:
                        rdfa_item[prop_name] = prop_value
                
                if rdfa_item:
                    rdfa_data.append(rdfa_item)
            
            # Content structure analysis
            headings = {}
            for i in range(1, 7):
                heading_tags = soup.find_all(f'h{i}')
                headings[f'h{i}'] = [h.get_text().strip() for h in heading_tags if h.get_text().strip()]
            
            # Links analysis
            links = []
            for link in soup.find_all('a', href=True):
                link_data = {
                    'url': link.get('href'),
                    'text': link.get_text().strip(),
                    'title': link.get('title', '')
                }
                if link_data['url'] and link_data['text']:
                    links.append(link_data)
            
            # Images analysis
            images = []
            images_without_alt = 0
            for img in soup.find_all('img'):
                img_data = {
                    'src': img.get('src', ''),
                    'alt': img.get('alt', ''),
                    'title': img.get('title', '')
                }
                images.append(img_data)
                if not img_data['alt']:
                    images_without_alt += 1
            
            # Tables analysis
            tables = []
            for table in soup.find_all('table'):
                table_data = {
                    'headers': [],
                    'rows': [],
                    'caption': ''
                }
                
                caption = table.find('caption')
                if caption:
                    table_data['caption'] = caption.get_text().strip()
                
                # Extract headers
                thead = table.find('thead')
                if thead:
                    for th in thead.find_all('th'):
                        table_data['headers'].append(th.get_text().strip())
                
                # Extract rows
                tbody = table.find('tbody') or table
                for tr in tbody.find_all('tr'):
                    row = []
                    for td in tr.find_all(['td', 'th']):
                        row.append(td.get_text().strip())
                    if row:
                        table_data['rows'].append(row)
                
                if table_data['headers'] or table_data['rows']:
                    tables.append(table_data)
            
            # Lists analysis
            lists = []
            for list_elem in soup.find_all(['ul', 'ol']):
                list_data = {
                    'type': list_elem.name,
                    'items': []
                }
                for li in list_elem.find_all('li'):
                    list_data['items'].append(li.get_text().strip())
                if list_data['items']:
                    lists.append(list_data)
            
            # Technical SEO
            robots_meta = soup.find('meta', attrs={'name': 'robots'})
            robots_content = robots_meta.get('content') if robots_meta else None
            
            viewport = soup.find('meta', attrs={'name': 'viewport'})
            viewport_content = viewport.get('content') if viewport else None
            
            # Hreflang
            hreflang = []
            for link in soup.find_all('link', attrs={'rel': 'alternate', 'hreflang': True}):
                hreflang.append({
                    'lang': link.get('hreflang'),
                    'url': link.get('href')
                })
            
            # Content metrics
            # Remove scripts and styles for text analysis
            for script in soup(["script", "style", "nav", "footer", "header"]):
                script.decompose()
            
            text_content = soup.get_text()
            words = text_content.split()
            word_count = len(words)
            
            # Estimate reading time (200 words per minute)
            reading_time = max(1, word_count // 200)
            
            # Count paragraphs
            paragraphs = soup.find_all('p')
            paragraph_count = len([p for p in paragraphs if p.get_text().strip()])
            
            # Count sentences (rough estimate)
            sentences = text_content.replace('!', '.').replace('?', '.').split('.')
            sentence_count = len([s for s in sentences if s.strip()])
            
            # Links without text
            links_without_text = len([link for link in soup.find_all('a', href=True) if not link.get_text().strip()])
            
            # Heading structure analysis
            heading_structure_score = self._analyze_heading_structure(headings)
            
            # Performance indicators
            content_size = len(html)
            image_count = len(soup.find_all('img'))
            script_count = len(soup.find_all('script'))
            stylesheet_count = len(soup.find_all('link', attrs={'rel': 'stylesheet'}))
            
            return {
                'title': title_text,
                'meta_description': meta_description,
                'meta_keywords': meta_keywords_text,
                'canonical_url': canonical_url,
                'language': language_text,
                'charset': charset_text,
                'og_title': og_data.get('title'),
                'og_description': og_data.get('description'),
                'og_image': og_data.get('image'),
                'og_url': og_data.get('url'),
                'og_type': og_data.get('type'),
                'og_site_name': og_data.get('site_name'),
                'twitter_card': twitter_data.get('card'),
                'twitter_title': twitter_data.get('title'),
                'twitter_description': twitter_data.get('description'),
                'twitter_image': twitter_data.get('image'),
                'json_ld': json_ld_data,
                'microdata': microdata,
                'rdfa': rdfa_data,
                'headings': headings,
                'links': links,
                'images': images,
                'tables': tables,
                'lists': lists,
                'robots_meta': robots_content,
                'viewport': viewport_content,
                'hreflang': hreflang,
                'word_count': word_count,
                'reading_time': reading_time,
                'paragraph_count': paragraph_count,
                'sentence_count': sentence_count,
                'images_without_alt': images_without_alt,
                'links_without_text': links_without_text,
                'heading_structure_score': heading_structure_score,
                'content_size': content_size,
                'image_count': image_count,
                'script_count': script_count,
                'stylesheet_count': stylesheet_count,
                'text': text_content
            }
            
        except Exception as e:
            logger.warning(f"Could not extract comprehensive data from HTML: {e}")
            return {'text': ''}
    
    def _analyze_heading_structure(self, headings: Dict[str, List[str]]) -> float:
        """Analyze heading structure for accessibility and SEO."""
        score = 0.0
        
        # Check for H1
        if headings.get('h1'):
            score += 1.0
        
        # Check for proper hierarchy
        levels = [int(h[1]) for h in headings.keys() if h.startswith('h')]
        if levels:
            levels.sort()
            # Check if levels are sequential (no gaps)
            expected = list(range(levels[0], levels[-1] + 1))
            if levels == expected:
                score += 1.0
        
        # Check for multiple H1s (should be avoided)
        if len(headings.get('h1', [])) <= 1:
            score += 0.5
        
        return min(score, 2.0)  # Max score of 2.0
    
    async def crawl_url(self, url: str) -> PageSnapshot:
        """Crawl a single URL."""
        domain_semaphore = self._get_domain_semaphore(url)
        
        async with domain_semaphore:
            try:
                # Use Crawl4AI if requested and available
                if self.use_crawl4ai and self._crawl4ai_available:
                    return await self._crawl_with_crawl4ai(url)
                # Check robots.txt if enabled and not bypassing
                if self.respect_robots and not self.bypass_robots and not self._check_robots_txt(url):
                    logger.info(f"URL blocked by robots.txt: {url}")
                    return PageSnapshot(
                        url=url,
                        fetched_at=datetime.now(),
                        final_url=url,
                        status=403,
                        render_mode="blocked",
                        robots_ok=False,
                        cache_hit=False,
                        headers={},
                        html_hash="",
                        html="",
                        text=""
                    )
                
                # Check cache first
                cached = self._load_from_cache(url)
                if cached:
                    logger.info(f"Using cached content for {url}")
                    cached.cache_hit = True
                    return cached
                
                # Rate limiting per domain
                domain = urlparse(url).netloc
                if domain in self._domain_last_request:
                    time_since_last = time.time() - self._domain_last_request[domain]
                    if time_since_last < 1.0:  # 1 second between requests per domain
                        await asyncio.sleep(1.0 - time_since_last)
                
                self._domain_last_request[domain] = time.time()
                
                # Fetch URL with retry logic
                logger.info(f"Crawling {url}")
                html, status, headers = await self._fetch_url_with_retry(url)
                
                # Extract comprehensive data
                extracted_data = self._extract_comprehensive_data(html, url)
                
                # Create HTML hash for change detection
                html_hash = hashlib.sha256(html.encode()).hexdigest()[:16]
                
                # Create comprehensive snapshot
                snapshot = PageSnapshot(
                    url=url,
                    fetched_at=datetime.now(),
                    final_url=url,
                    status=status,
                    render_mode="server",  # Real crawler doesn't do JS rendering
                    robots_ok=True,
                    cache_hit=False,
                    headers=headers,
                    html_hash=html_hash,
                    html=html,
                    text=extracted_data.get('text', ''),
                    # Enhanced extraction fields
                    title=extracted_data.get('title'),
                    meta_description=extracted_data.get('meta_description'),
                    meta_keywords=extracted_data.get('meta_keywords'),
                    canonical_url=extracted_data.get('canonical_url'),
                    language=extracted_data.get('language'),
                    charset=extracted_data.get('charset'),
                    # Open Graph data
                    og_title=extracted_data.get('og_title'),
                    og_description=extracted_data.get('og_description'),
                    og_image=extracted_data.get('og_image'),
                    og_url=extracted_data.get('og_url'),
                    og_type=extracted_data.get('og_type'),
                    og_site_name=extracted_data.get('og_site_name'),
                    # Twitter Card data
                    twitter_card=extracted_data.get('twitter_card'),
                    twitter_title=extracted_data.get('twitter_title'),
                    twitter_description=extracted_data.get('twitter_description'),
                    twitter_image=extracted_data.get('twitter_image'),
                    # Structured data
                    json_ld=extracted_data.get('json_ld', []),
                    microdata=extracted_data.get('microdata', []),
                    rdfa=extracted_data.get('rdfa', []),
                    # Content analysis
                    headings=extracted_data.get('headings', {}),
                    links=extracted_data.get('links', []),
                    images=extracted_data.get('images', []),
                    tables=extracted_data.get('tables', []),
                    lists=extracted_data.get('lists', []),
                    # Technical SEO
                    robots_meta=extracted_data.get('robots_meta'),
                    viewport=extracted_data.get('viewport'),
                    hreflang=extracted_data.get('hreflang', []),
                    # Content metrics
                    word_count=extracted_data.get('word_count', 0),
                    reading_time=extracted_data.get('reading_time', 0),
                    paragraph_count=extracted_data.get('paragraph_count', 0),
                    sentence_count=extracted_data.get('sentence_count', 0),
                    # Accessibility
                    images_without_alt=extracted_data.get('images_without_alt', 0),
                    links_without_text=extracted_data.get('links_without_text', 0),
                    heading_structure_score=extracted_data.get('heading_structure_score', 0.0),
                    # Performance indicators
                    content_size=extracted_data.get('content_size', 0),
                    image_count=extracted_data.get('image_count', 0),
                    script_count=extracted_data.get('script_count', 0),
                    stylesheet_count=extracted_data.get('stylesheet_count', 0)
                )
                
                # Save to cache
                self._save_to_cache(snapshot)
                
                return snapshot
                
            except Exception as e:
                logger.error(f"Failed to crawl {url}: {e}")
                return PageSnapshot(
                    url=url,
                    fetched_at=datetime.now(),
                    final_url=url,
                    status=0,
                    render_mode="failed",
                    robots_ok=False,
                    cache_hit=False,
                    headers={},
                    html_hash="",
                    html="",
                    text=""
                )

    async def _crawl_with_crawl4ai(self, url: str) -> PageSnapshot:
        """Use Crawl4AI to fetch page content and extract comprehensive data. No fallback here."""
        from crawl4ai import AsyncWebCrawler  # type: ignore
        logger.info(f"Crawl4AI crawling {url}")
        async with AsyncWebCrawler(user_agent=self.user_agent, concurrent_requests=self.max_concurrency) as c4:
            crawl_result = await c4.arun(url)
            
            # Extract basic fields
            final_url = getattr(crawl_result, 'final_url', url)
            status = getattr(crawl_result, 'status_code', 200)
            headers = getattr(crawl_result, 'headers', {}) or {}
            html = getattr(crawl_result, 'html', '') or ''

            # Extract all available text formats
            readability_text = getattr(crawl_result, 'readability_text', '') or ''
            plain_text = getattr(crawl_result, 'text', '') or ''
            markdown = getattr(crawl_result, 'markdown', '') or ''
            
            # Choose primary text based on Crawl4AI mode
            if self.crawl4ai_mode == 'readability':
                text = readability_text or plain_text or ''
            elif self.crawl4ai_mode == 'raw':
                text = plain_text or ''
            else:  # auto
                text = readability_text or plain_text or ''

            # Extract additional Crawl4AI data
            screenshot_path = getattr(crawl_result, 'screenshot_path', None)
            extracted_content = getattr(crawl_result, 'extracted_content', None)
            
            # Create comprehensive metadata from Crawl4AI result
            crawl4ai_metadata = {
                'crawl4ai_version': getattr(crawl_result, 'crawl4ai_version', None),
                'crawl_timestamp': getattr(crawl_result, 'crawl_timestamp', None),
                'crawl_duration': getattr(crawl_result, 'crawl_duration', None),
                'page_title': getattr(crawl_result, 'page_title', None),
                'page_description': getattr(crawl_result, 'page_description', None),
                'page_keywords': getattr(crawl_result, 'page_keywords', None),
                'page_language': getattr(crawl_result, 'page_language', None),
                'page_author': getattr(crawl_result, 'page_author', None),
                'page_canonical': getattr(crawl_result, 'page_canonical', None),
                'page_og_title': getattr(crawl_result, 'page_og_title', None),
                'page_og_description': getattr(crawl_result, 'page_og_description', None),
                'page_og_image': getattr(crawl_result, 'page_og_image', None),
                'page_og_url': getattr(crawl_result, 'page_og_url', None),
                'page_og_type': getattr(crawl_result, 'page_og_type', None),
                'page_og_site_name': getattr(crawl_result, 'page_og_site_name', None),
                'page_twitter_card': getattr(crawl_result, 'page_twitter_card', None),
                'page_twitter_title': getattr(crawl_result, 'page_twitter_title', None),
                'page_twitter_description': getattr(crawl_result, 'page_twitter_description', None),
                'page_twitter_image': getattr(crawl_result, 'page_twitter_image', None),
                'page_robots': getattr(crawl_result, 'page_robots', None),
                'page_viewport': getattr(crawl_result, 'page_viewport', None),
                'page_hreflang': getattr(crawl_result, 'page_hreflang', None),
                'page_links': getattr(crawl_result, 'page_links', []),
                'page_images': getattr(crawl_result, 'page_images', []),
                'page_tables': getattr(crawl_result, 'page_tables', []),
                'page_lists': getattr(crawl_result, 'page_lists', []),
                'page_json_ld': getattr(crawl_result, 'page_json_ld', []),
                'page_microdata': getattr(crawl_result, 'page_microdata', []),
                'page_rdfa': getattr(crawl_result, 'page_rdfa', []),
                'page_word_count': getattr(crawl_result, 'page_word_count', 0),
                'page_reading_time': getattr(crawl_result, 'page_reading_time', 0),
                'page_paragraph_count': getattr(crawl_result, 'page_paragraph_count', 0),
                'page_sentence_count': getattr(crawl_result, 'page_sentence_count', 0),
                'page_images_without_alt': getattr(crawl_result, 'page_images_without_alt', 0),
                'page_links_without_text': getattr(crawl_result, 'page_links_without_text', 0),
                'page_heading_structure_score': getattr(crawl_result, 'page_heading_structure_score', 0.0),
                'page_content_size': getattr(crawl_result, 'page_content_size', 0),
                'page_image_count': getattr(crawl_result, 'page_image_count', 0),
                'page_script_count': getattr(crawl_result, 'page_script_count', 0),
                'page_stylesheet_count': getattr(crawl_result, 'page_stylesheet_count', 0),
                'page_load_time': getattr(crawl_result, 'page_load_time', None)
            }

            # Use comprehensive extraction data
            extracted_data = self._extract_comprehensive_data(html, url, use_crawl4ai_text=False)
            
            # Override with Crawl4AI data where available
            extracted_data.update({
                'text': text,
                'markdown': markdown,
                'readability_text': readability_text,
                'raw_text': plain_text,
                'screenshot_path': screenshot_path,
                'extracted_content': extracted_content,
                'crawl4ai_metadata': crawl4ai_metadata,
                # Override basic fields with Crawl4AI data
                'title': crawl4ai_metadata.get('page_title') or extracted_data.get('title'),
                'meta_description': crawl4ai_metadata.get('page_description') or extracted_data.get('meta_description'),
                'meta_keywords': crawl4ai_metadata.get('page_keywords') or extracted_data.get('meta_keywords'),
                'canonical_url': crawl4ai_metadata.get('page_canonical') or extracted_data.get('canonical_url'),
                'language': crawl4ai_metadata.get('page_language') or extracted_data.get('language'),
                'og_title': crawl4ai_metadata.get('page_og_title') or extracted_data.get('og_title'),
                'og_description': crawl4ai_metadata.get('page_og_description') or extracted_data.get('og_description'),
                'og_image': crawl4ai_metadata.get('page_og_image') or extracted_data.get('og_image'),
                'og_url': crawl4ai_metadata.get('page_og_url') or extracted_data.get('og_url'),
                'og_type': crawl4ai_metadata.get('page_og_type') or extracted_data.get('og_type'),
                'og_site_name': crawl4ai_metadata.get('page_og_site_name') or extracted_data.get('og_site_name'),
                'twitter_card': crawl4ai_metadata.get('page_twitter_card') or extracted_data.get('twitter_card'),
                'twitter_title': crawl4ai_metadata.get('page_twitter_title') or extracted_data.get('twitter_title'),
                'twitter_description': crawl4ai_metadata.get('page_twitter_description') or extracted_data.get('twitter_description'),
                'twitter_image': crawl4ai_metadata.get('page_twitter_image') or extracted_data.get('twitter_image'),
                'robots_meta': crawl4ai_metadata.get('page_robots') or extracted_data.get('robots_meta'),
                'viewport': crawl4ai_metadata.get('page_viewport') or extracted_data.get('viewport'),
                'hreflang': crawl4ai_metadata.get('page_hreflang') or extracted_data.get('hreflang'),
                'links': crawl4ai_metadata.get('page_links') or extracted_data.get('links'),
                'images': crawl4ai_metadata.get('page_images') or extracted_data.get('images'),
                'tables': crawl4ai_metadata.get('page_tables') or extracted_data.get('tables'),
                'lists': crawl4ai_metadata.get('page_lists') or extracted_data.get('lists'),
                'json_ld': crawl4ai_metadata.get('page_json_ld') or extracted_data.get('json_ld'),
                'microdata': crawl4ai_metadata.get('page_microdata') or extracted_data.get('microdata'),
                'rdfa': crawl4ai_metadata.get('page_rdfa') or extracted_data.get('rdfa'),
                'word_count': crawl4ai_metadata.get('page_word_count') or extracted_data.get('word_count'),
                'reading_time': crawl4ai_metadata.get('page_reading_time') or extracted_data.get('reading_time'),
                'paragraph_count': crawl4ai_metadata.get('page_paragraph_count') or extracted_data.get('paragraph_count'),
                'sentence_count': crawl4ai_metadata.get('page_sentence_count') or extracted_data.get('sentence_count'),
                'images_without_alt': crawl4ai_metadata.get('page_images_without_alt') or extracted_data.get('images_without_alt'),
                'links_without_text': crawl4ai_metadata.get('page_links_without_text') or extracted_data.get('links_without_text'),
                'heading_structure_score': crawl4ai_metadata.get('page_heading_structure_score') or extracted_data.get('heading_structure_score'),
                'content_size': crawl4ai_metadata.get('page_content_size') or extracted_data.get('content_size'),
                'image_count': crawl4ai_metadata.get('page_image_count') or extracted_data.get('image_count'),
                'script_count': crawl4ai_metadata.get('page_script_count') or extracted_data.get('script_count'),
                'stylesheet_count': crawl4ai_metadata.get('page_stylesheet_count') or extracted_data.get('stylesheet_count'),
                'load_time': crawl4ai_metadata.get('page_load_time') or extracted_data.get('load_time')
            })

            html_hash = hashlib.sha256(html.encode()).hexdigest()[:16]
            snapshot = PageSnapshot(
                url=url,
                fetched_at=datetime.now(),
                final_url=final_url,
                status=status,
                render_mode="crawl4ai",
                robots_ok=True,
                cache_hit=False,
                headers=headers,
                html_hash=html_hash,
                html=html,
                **extracted_data  # Unpack all the comprehensive data
            )
            self._save_to_cache(snapshot)
            return snapshot
    
    async def crawl_urls(self, urls: List[str]) -> List[PageSnapshot]:
        """Crawl multiple URLs with concurrency control."""
        # Global concurrency limit
        global_semaphore = asyncio.Semaphore(self.max_concurrency)
        
        async def crawl_with_limit(url: str) -> PageSnapshot:
            async with global_semaphore:
                return await self.crawl_url(url)
        
        # Create tasks for all URLs
        tasks = [crawl_with_limit(url) for url in urls]
        
        # Execute with progress tracking
        results = []
        for task in asyncio.as_completed(tasks):
            result = await task
            results.append(result)
            logger.info(f"Crawled {result.url} (status: {result.status}, mode: {result.render_mode})")
        
        # Close session
        if self._session:
            await self._session.close()
            self._session = None
        
        return results
