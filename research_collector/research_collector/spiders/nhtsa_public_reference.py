"""Fetch two fixed NHTSA public reference pages; do not follow links."""
from datetime import datetime,timezone
from hashlib import sha256
from scrapy import Spider,Request
class NhtsaPublicReferenceSpider(Spider):
 name="nhtsa_public_reference"
 allowed_domains=["nhtsa.gov","www.nhtsa.gov"]
 start_urls=["https://www.nhtsa.gov/recalls","https://www.nhtsa.gov/nhtsa-datasets-and-apis"]
 def start_requests(self):
  for url in self.start_urls: yield Request(url,callback=self.parse,dont_filter=True)
 def parse(self,response):
  if response.status!=200 or response.url not in self.start_urls: return
  canonical=response.css('link[rel="canonical"]::attr(href)').get() or response.url
  if not canonical.startswith("https://www.nhtsa.gov/"): return
  title=response.css("title::text").get(default="").strip()[:300]
  text=" ".join(" ".join(response.css("main ::text").getall()).split())[:100000]
  yield {"publisher":"National Highway Traffic Safety Administration","source_url":response.url,"canonical_url":canonical,"title":title,"retrieved_at":datetime.now(timezone.utc).isoformat(),"content_sha256":sha256(response.body).hexdigest(),"extracted_text":text,"classification":"PUBLIC_GOVERNMENT_REFERENCE","use_limit":"Reference/research only; preserve attribution and source terms; not individual claim evidence."}
