MODEL_NAME = "gemini-3.5-flash-lite"
GEMINI_KEY_ENV = "GEMINI_API_KEY"

# Seconds to wait for one Gemini request (DECISIONS.md, entry 32).
LLM_TIMEOUT_SECONDS = 60

TAVILY_KEY_ENV = "TAVILY_API_KEY"
TAVILY_SEARCH_URL = "https://api.tavily.com/search"
# "basic" costs 1 Tavily credit per search; "advanced" costs 2.
SEARCH_DEPTH = "basic"
# Results per search and seconds per Tavily request (DECISIONS.md, entry 34).
SEARCH_MAX_RESULTS = 5
SEARCH_TIMEOUT_SECONDS = 20

# Agent limits per claim (PLAN.md, section 2). Retries do not count as calls.
MAX_LLM_CALLS = 6  # the last call is reserved for finish
MAX_SEARCHES = 3
MAX_PAGES = 6  # read_page attempts; failed attempts count, refusals and repeats do not

# Retries of a failed Gemini or Tavily request (R1). Page reads are not retried.
MAX_RETRIES = 3  # retries after the first attempt
RETRY_WAITS_SECONDS = (2, 4, 8)  # wait before retry 1, 2 and 3
# A service may ask for its own wait. A longer wait than this means no retry.
MAX_RETRY_WAIT_SECONDS = 60

# Quote check (E3): shorter quotes can be found on almost any page.
MIN_QUOTE_WORDS = 3

# Page reader limits (PLAN.md, section 2; E1).
PAGE_MAX_CHARS = 8000  # characters of page text the model sees
PAGE_TIMEOUT_SECONDS = 15  # target time per page, see reader.py for why it is not a hard limit
PAGE_MAX_BYTES = 2_000_000  # decompressed download size
PAGE_MAX_REDIRECTS = 5
# An honest User-Agent with contact information (Wikimedia asks bots for it). Not a browser.
READER_USER_AGENT = "FactCheck/0.1 (https://github.com/aydoshi/final-AI-course; student fact-checking project)"

# Longest claim the Streamlit page accepts (U1). Not part of the cache fingerprint.
MAX_CLAIM_CHARS = 500

# Cache (R2). run_agent uses this folder unless it is given another one or None.
CACHE_DIR = ".cache"
# Raise by one when code changes what is saved, or how a check is made in a file
# outside agent.FINGERPRINT_SOURCES (for example schemas.py), so old entries are not used.
CACHE_VERSION = 1
