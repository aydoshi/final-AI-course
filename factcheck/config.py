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
