# -*- coding: utf-8 -*-
"""
MCP client for SocialGraph server.
Wraps LangChain MCP adapters with retry, timeout, and logging.
"""
import asyncio
import logging
from typing import Any, List, Optional

logger = logging.getLogger(__name__)

# Network errors we treat as "MCP unreachable" → return empty instead of crash
try:
    import httpx
    _CONNECT_ERRORS = (httpx.ConnectError, httpx.ConnectTimeout, ConnectionError, OSError)
except Exception:
    _CONNECT_ERRORS = (ConnectionError, OSError)

# MCP server URL (from homework Colab)
MCP_URL = "https://ftec5660.ngrok.app/mcp"
MCP_HEADERS = {"ngrok-skip-browser-warning": "true"}


async def _get_tools():
    """Lazy load MCP tools (async)."""
    from langchain_mcp_adapters.client import MultiServerMCPClient
    client = MultiServerMCPClient({
        "social_graph": {
            "transport": "http",
            "url": MCP_URL,
            "headers": MCP_HEADERS,
        }
    })
    tools = await client.get_tools()
    by_name = {t.name: t for t in tools}
    # Register preferred names (e.g. search_facebook_users) so we can call by our name
    for preferred, aliases in _TOOL_ALIASES.items():
        for alt in aliases:
            if alt in by_name:
                by_name[preferred] = by_name[alt]
                break
    return by_name


_tools_cache: Optional[dict] = None

# Map our preferred names to possible MCP tool names (e.g. underscore vs space)
_TOOL_ALIASES = {
    "search_facebook_users": ["search_facebook_users", "search facebook users"],
    "get_facebook_profile": ["get_facebook_profile", "get facebook profile"],
    "get_facebook_mutual_friends": ["get_facebook_mutual_friends", "get facebook mutual friends"],
    "search_linkedin_people": ["search_linkedin_people", "search linkedin people"],
    "get_linkedin_profile": ["get_linkedin_profile", "get linkedin profile"],
    "get_linkedin_interactions": ["get_linkedin_interactions", "get linkedin interactions"],
}


async def _tool(name: str) -> Any:
    global _tools_cache
    if _tools_cache is None:
        _tools_cache = await _get_tools()
    t = _tools_cache.get(name)
    if t is not None:
        return t
    for alt in _TOOL_ALIASES.get(name, []):
        t = _tools_cache.get(alt)
        if t is not None:
            return t
    return None


def _search_result_to_list(out: Any) -> List[Any]:
    """Parse MCP search result: list → as-is; dict → results/data/items; else []."""
    if isinstance(out, list):
        return out
    if isinstance(out, dict):
        for key in ("results", "data", "items", "content"):
            if key in out and isinstance(out[key], list):
                return out[key]
        # Some APIs return the list at top level under a single key
        for v in out.values():
            if isinstance(v, list):
                return v
    return []


async def _invoke(name: str, args: dict, max_retries: int = 2) -> Any:
    tool = await _tool(name)
    if tool is None:
        raise RuntimeError(f"MCP tool not found: {name}")
    last_err = None
    for attempt in range(max_retries + 1):
        try:
            logger.info("MCP call %s | request=%s", name, args)
            out = await asyncio.wait_for(tool.ainvoke(args), timeout=30.0)
            # Debug: real return shape (type, keys if dict, truncated sample for diagnosis)
            if isinstance(out, dict):
                logger.info("MCP call %s | success | type=dict | keys=%s", name, list(out.keys()))
                logger.info("MCP call %s | sample=%s", name, str(out)[:300])
            else:
                logger.info("MCP call %s | success | type=%s | len=%s", name, type(out).__name__, len(out) if hasattr(out, "__len__") else "?")
                sample = (str(out) if not isinstance(out, list) else f"list[{len(out)} items]")[:300]
                logger.info("MCP call %s | sample=%s", name, sample)
            return out
        except asyncio.TimeoutError as e:
            last_err = e
            logger.warning("MCP call %s timeout (attempt %s)", name, attempt + 1)
        except Exception as e:
            last_err = e
            logger.warning("MCP call %s error: %s (attempt %s)", name, e, attempt + 1)
        if attempt < max_retries:
            await asyncio.sleep(1.0)
    raise last_err


# --- Facebook ---

async def search_facebook_users(
    q: str,
    limit: int = 20,
    fuzzy: bool = True,
) -> list:
    """Find Facebook users by display name (supports fuzzy)."""
    try:
        out = await _invoke("search_facebook_users", {"q": q, "limit": limit, "fuzzy": fuzzy})
        return _search_result_to_list(out)
    except _CONNECT_ERRORS as e:
        logger.warning("MCP unreachable (search_facebook_users): %s", e)
        return []


async def get_facebook_profile(user_id: Any) -> dict:
    """Retrieve complete Facebook profile. user_id can be int or str (pass as-is to MCP)."""
    try:
        out = await _invoke("get_facebook_profile", {"user_id": user_id})
        return out if isinstance(out, dict) else {}
    except _CONNECT_ERRORS as e:
        logger.warning("MCP unreachable (get_facebook_profile): %s", e)
        return {}


async def get_facebook_mutual_friends(user_id_1: int, user_id_2: int) -> dict:
    """Mutual friends between two users."""
    out = await _invoke("get_facebook_mutual_friends", {"user_id_1": user_id_1, "user_id_2": user_id_2})
    return out if isinstance(out, dict) else {"mutual_friends": [], "mutual_count": 0}


# --- LinkedIn ---

async def search_linkedin_people(
    q: str,
    location: Optional[str] = None,
    industry: Optional[str] = None,
    limit: int = 20,
    fuzzy: bool = True,
) -> list:
    """Search LinkedIn by name, skills, or keywords."""
    args = {"q": q, "limit": limit, "fuzzy": fuzzy}
    if location is not None:
        args["location"] = location
    if industry is not None:
        args["industry"] = industry
    try:
        out = await _invoke("search_linkedin_people", args)
        return _search_result_to_list(out)
    except _CONNECT_ERRORS as e:
        logger.warning("MCP unreachable (search_linkedin_people): %s", e)
        return []


async def get_linkedin_profile(person_id: Any) -> dict:
    """Retrieve complete LinkedIn profile. person_id can be int or str (pass as-is to MCP)."""
    try:
        out = await _invoke("get_linkedin_profile", {"person_id": person_id})
        return out if isinstance(out, dict) else {}
    except _CONNECT_ERRORS as e:
        logger.warning("MCP unreachable (get_linkedin_profile): %s", e)
        return {}


async def get_linkedin_interactions(person_id: int) -> dict:
    """LinkedIn engagement (post count, likes, etc.)."""
    out = await _invoke("get_linkedin_interactions", {"person_id": person_id})
    return out if isinstance(out, dict) else {}
