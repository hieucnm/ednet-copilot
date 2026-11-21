"""MCP server exposing the network's documents and data through the same governed tool registry.

Any MCP client (Claude Desktop, an IDE, another agent) can read network documents, but only as the *person this
server was started for* (``--as coordinator``): the registry checks the agent's access class and that person's role
on every call, scope filtering hides other institutions' internal notes, and every call is written to the audit
log. Results leave this process for a third-party client, so they are PII-masked first; the vault that could undo
the masking never leaves the backend. There is no send, publish or release tool: a client cannot ask for one.

    python -m ednet.mcp_server --as coordinator            # stdio transport
"""

from __future__ import annotations

import argparse

from .identity import ROLE_AGENT, Principal
from .tools import ToolContext, ToolDenied, ToolError
from .wiring import System, build_system

AGENT = Principal("mcp-client", ROLE_AGENT)


def build_mcp(sys_: System, requester: Principal, ledger: list[str] | None = None):
    try:  # mcp 2.x renamed FastMCP
        from mcp.server.mcpserver import MCPServer as FastMCP
    except ImportError:
        from mcp.server.fastmcp import FastMCP

    mcp = FastMCP("ednet-docs", instructions="Read-only access to an education network's documents and KPIs. Text is PII-masked; tokens such as <PERSON_3> stand for people.")
    ctx = ToolContext(requester=requester, docs=sys_.docs, retriever=sys_.retriever, kpi=sys_.kpi, approvals=sys_.approvals)
    ctx.ledger.extend(ledger or [])

    def call(name: str, args: dict) -> str:
        try:
            out = sys_.registry.call(AGENT, ctx, name, {k: v for k, v in args.items() if v is not None})
        except (ToolDenied, ToolError) as exc:
            raise ValueError(str(exc)) from exc
        return sys_.llm.mask(out)  # the client is a third party

    @mcp.tool()
    def search_documents(query: str, k: int = 5) -> str:
        """Search network documents (hybrid BM25 + vector). Returns passages as [doc_id start-end] text."""
        return call("search_documents", {"query": query, "k": k})

    @mcp.tool()
    def list_documents(kind: str | None = None, date_from: str | None = None, date_to: str | None = None) -> str:
        """List the documents you may read (id, title, kind, date, language). kind: minutes, plan, report, mou, data."""
        return call("list_documents", {"kind": kind, "from": date_from, "to": date_to})

    @mcp.tool()
    def get_document(doc_id: str, start: int = 0, end: int | None = None) -> str:
        """Read a slice of one document by id (character offsets)."""
        return call("get_document", {"doc_id": doc_id, "start": start, "end": end})

    @mcp.tool()
    def query_kpi(metric: str, program: str | None = None, quarter: str | None = None, institution: str | None = None) -> str:
        """Aggregate programme KPIs. metric: enrolled | completed | lab_hours | completion_rate."""
        return call("query_kpi", {"metric": metric, "program": program, "quarter": quarter, "institution": institution})

    @mcp.tool()
    def list_commitments() -> str:
        """List recorded commitments (read only)."""
        return call("list_commitments", {})

    return mcp


def main() -> None:
    from .server import PERSONA_SPEC

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--as", dest="persona", default="viewer", choices=sorted(PERSONA_SPEC), help="the person this server acts for (default: least privileged)")
    ap.add_argument("--data", default="data/mstn")
    ap.add_argument("--runs-dir", default="runs/mcp")
    ap.add_argument("--live-embed", action="store_true", help="real embeddings (costs a little); default hash embeddings")
    a = ap.parse_args()
    role, pid, inst, _ = PERSONA_SPEC[a.persona]
    sys_ = build_system(a.data, a.runs_dir, offline_embed=not a.live_embed)
    sys_.retriever.build_vectors()
    build_mcp(sys_, Principal(f"{a.persona}:{pid}", role, inst)).run()


if __name__ == "__main__":
    main()
