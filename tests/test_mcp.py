import asyncio

import pytest

pytest.importorskip("mcp")

from ednet.identity import ROLE_COORDINATOR, ROLE_VIEWER, Principal
from ednet.mcp_server import build_mcp
from ednet.wiring import build_system


def _call(mcp, name, args) -> tuple[str, bool]:
    """(text, is_error) for both SDK generations: errors come back as an error result or as an exception."""
    try:
        res = asyncio.run(mcp.call_tool(name, args))
    except Exception as exc:
        return str(exc), True
    if isinstance(res, tuple):
        res = res[0]
    content = getattr(res, "content", res)
    return "\n".join(c.text for c in content if hasattr(c, "text")), bool(getattr(res, "isError", False))


def _sys():
    return build_system("data/mstn", "runs/test_mcp", env_path="/nonexistent", offline_embed=True)


def test_mcp_lists_only_read_tools_and_masks_pii():
    s = _sys()
    s.retriever.build_vectors()
    mcp = build_mcp(s, Principal("c", ROLE_COORDINATOR, "U02"))
    names = {t.name for t in asyncio.run(mcp.list_tools())}
    assert names == {"search_documents", "list_documents", "get_document", "query_kpi", "list_commitments"}  # no send, publish, release, draft
    out, err = _call(mcp, "search_documents", {"query": "contact phone email", "k": 5})
    assert not err and out
    person = s.facts["people"][0]
    assert person["phone"] not in out and person["email"] not in out


def test_mcp_enforces_the_requester_role_and_tenant():
    s = _sys()
    s.retriever.build_vectors()
    viewer = build_mcp(s, Principal("v", ROLE_VIEWER, "E01"))
    text, err = _call(viewer, "query_kpi", {"metric": "enrolled"})
    assert err
    assert any(e.action == "tool.denied" and "may not use this tool" in e.payload["reason"] for e in s.audit.events())  # the SDK hides the reason from the client; the audit log keeps it
    coord = build_mcp(s, Principal("c", ROLE_COORDINATOR, "U02"))
    text, err = _call(coord, "get_document", {"doc_id": "internal_U01"})  # another institution's internal notes
    assert err
