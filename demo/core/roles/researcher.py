"""Researcher role (optional): search queries -> web search -> distilled sources.

The only role that touches the network. Its failures never abort the build: every failure path
returns the "skipped" form of the artifact and the curriculum architect sees empty notes.
"""

from backends.search import SearchError
from core.context import ArtifactError, BuildContext, call_role
from core.parsing import ModelOutputError
from core.prompts import SNIPPET_CHARS, load_prompt, render_results_block, sanitize

STEP = "[1/5] Researcher"
MAX_QUERIES = 5
MIN_QUERIES = 3
MAX_RESULTS = 25
NOTES_CHARS = 600
CAPS = {"subtopics": 12, "terminology": 20, "prerequisites": 20, "resources": 10, "recent_changes": 8}
FIELDS = {
    "subtopics": ("name", "why"),
    "terminology": ("term", "definition"),
    "prerequisites": ("before", "after"),
    "resources": ("title", "url", "why"),
}


def empty_queries(reason: str) -> dict:
    return {"skipped": True, "reason": reason, "queries": [], "results": []}


def empty_sources(reason: str) -> dict:
    return {"skipped": True, "reason": reason, "subtopics": [], "terminology": [], "prerequisites": [],
            "resources": [], "recent_changes": [], "notes": ""}


def _clean_strings(items) -> list[str]:
    out: list[str] = []
    for s in items if isinstance(items, list) else []:
        if isinstance(s, str) and s.strip() and s.strip() not in out:
            out.append(s.strip())
    return out


def _first_line(e: Exception) -> str:
    return (str(e).splitlines() or [e.__class__.__name__])[0][:200]


# --- validators -------------------------------------------------------------

def validate_queries_reply(obj: dict, ctx: BuildContext) -> dict:
    """Model reply of research_queries.txt -> {"queries": [1..5 strings]}."""
    queries = _clean_strings(obj.get("queries") if isinstance(obj, dict) else None)
    if not queries:
        raise ArtifactError("no usable query strings")
    queries = [sanitize(q, 200) for q in queries[:MAX_QUERIES]]
    if len(queries) < MIN_QUERIES:
        ctx.warn(f"Researcher: only {len(queries)} search queries (expected {MIN_QUERIES}-{MAX_QUERIES})")
    return {"queries": queries}


def validate_queries(obj: dict, ctx: BuildContext) -> dict:
    """Validator for 01_queries.json (used on resume)."""
    if not isinstance(obj, dict):
        raise ArtifactError("not an object")
    if obj.get("skipped"):
        return empty_queries(str(obj.get("reason", "")))
    queries = _clean_strings(obj.get("queries"))
    results = obj.get("results")
    if not queries or not isinstance(results, list):
        raise ArtifactError("missing queries or results")
    clean = [r for r in results if isinstance(r, dict) and isinstance(r.get("url"), str)
             and r["url"].startswith(("http://", "https://"))]
    if not clean:
        raise ArtifactError("no usable results")
    return {"skipped": False, "reason": "", "queries": queries[:MAX_QUERIES], "results": clean[:MAX_RESULTS]}


def validate_sources(obj: dict, ctx: BuildContext, allowed_urls=None) -> dict:
    """Model reply of research_distil.txt, or 02_sources.json on resume -> sources artifact.

    Never raises: the researcher is optional, so a malformed reply becomes empty sources.
    `allowed_urls` (set of str) drops resources whose url the search never returned.
    """
    if not isinstance(obj, dict):
        return empty_sources("model_error: reply is not an object")
    if obj.get("skipped"):
        return empty_sources(str(obj.get("reason", "")))
    out: dict = {"skipped": False, "reason": ""}
    for key, fields in FIELDS.items():
        items = obj.get(key)
        clean = []
        for item in items if isinstance(items, list) else []:
            if not isinstance(item, dict) or not all(isinstance(item.get(f), str) and item[f].strip() for f in fields):
                ctx.warn(f"Researcher: dropped malformed {key} entry")
                continue
            entry = {f: sanitize(item[f], 300) for f in fields}
            if key == "resources" and allowed_urls is not None and entry["url"] not in allowed_urls:
                ctx.warn(f"Researcher: dropped resource with unknown url {entry['url'][:80]}")
                continue
            clean.append(entry)
        out[key] = clean[:CAPS[key]]
    out["recent_changes"] = _clean_strings(obj.get("recent_changes"))[:CAPS["recent_changes"]]
    notes = obj.get("notes", "")
    out["notes"] = sanitize(notes, NOTES_CHARS) if isinstance(notes, str) else ""
    return out


# --- the role ---------------------------------------------------------------

def run_search(ctx: BuildContext, queries: list[str]) -> list[dict]:
    """Execute every query; skip failing ones; dedupe by url; cap snippets and total count."""
    results, seen = [], set()
    for q in queries:
        try:
            hits = ctx.search.search(q, ctx.max_results_per_query)
        except SearchError as e:
            ctx.warn(f"Researcher: search failed for '{q}': {_first_line(e)}")
            continue
        for h in hits:
            url = str(h.get("url", "")).strip()
            if not url.startswith(("http://", "https://")) or url in seen:
                continue
            seen.add(url)
            results.append({
                "query": q,
                "title": sanitize(h.get("title", ""), 200),
                "url": url,
                "snippet": sanitize(h.get("snippet", ""), SNIPPET_CHARS),
            })
    return results[:MAX_RESULTS]


def research_queries(ctx: BuildContext) -> dict:
    """Stage 01: model writes queries, the search client runs them. Skipped when there is no client."""
    if ctx.search is None:
        ctx.report(f"{STEP}: skipped (no STUDYPLAN_SEARCH_API_KEY set; the plan stays fully local)")
        return empty_queries("no_api_key")
    ctx.report(f"{STEP}: writing search queries...")
    t0 = ctx.clock()
    prompt = load_prompt("research_queries").format(topic=ctx.inputs.topic, level=ctx.inputs.level)
    try:
        queries = call_role(ctx, "researcher", prompt, validate_queries_reply)["queries"]
    except (ModelOutputError, ArtifactError) as e:
        ctx.warn(f"Researcher: could not write queries ({_first_line(e)}); continuing without web notes")
        return empty_queries(f"model_error: {_first_line(e)}")
    ctx.report(f"{STEP}: searching the web ({len(queries)} queries via {ctx.search.name})...")
    results = run_search(ctx, queries)
    if not results:
        ctx.warn("Researcher: web search returned nothing; continuing without web notes")
        return empty_queries("search_failed: no results")
    ctx.report(f"{STEP}: {len(results)} results in {ctx.clock() - t0:.0f} s")
    return {"skipped": False, "reason": "", "queries": queries, "results": results}


def research_distil(ctx: BuildContext, queries: dict) -> dict:
    """Stage 02: model distils the raw results into structured notes. Empty when stage 01 was skipped."""
    if queries.get("skipped"):
        return empty_sources(str(queries.get("reason", "")))
    ctx.report(f"{STEP}: distilling {len(queries['results'])} results...")
    t0 = ctx.clock()
    prompt = load_prompt("research_distil").format(
        topic=ctx.inputs.topic, level=ctx.inputs.level,
        results_block=render_results_block(queries["results"]),
    )
    allowed = {r["url"] for r in queries["results"]}
    try:
        sources = call_role(ctx, "researcher", prompt, lambda obj, c: validate_sources(obj, c, allowed))
    except (ModelOutputError, ArtifactError) as e:
        ctx.warn(f"Researcher: could not distil results ({_first_line(e)}); continuing without web notes")
        return empty_sources(f"model_error: {_first_line(e)}")
    ctx.report(f"{STEP}: done in {ctx.clock() - t0:.0f} s ({len(sources['subtopics'])} sub-topics, "
               f"{len(sources['resources'])} resources)")
    return sources
