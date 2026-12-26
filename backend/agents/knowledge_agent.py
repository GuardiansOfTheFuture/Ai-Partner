"""Retrieve a vector shortlist, rerank it locally, then build bounded, attributed context."""
import asyncio
import logging
from backend.core.vector_store import search
from backend.agents.state import AgentState
from backend.services.retrieval import Passage, pack, rerank

logger = logging.getLogger(__name__)


async def knowledge_retrieval_node(state: AgentState) -> dict:
    msg = state.get("user_message", "")
    if not msg:
        return {"retrieved_context": ""}
    try:
        results = await asyncio.to_thread(search, msg, k=12)
        candidates = []
        for doc, _ in results:
            meta = doc.metadata or {}
            label = f"{meta.get('file_name') or '文档'}#{meta.get('chunk_index', '?')}"
            candidates.append(Passage(label, doc.page_content))
        chosen = rerank(msg, candidates)
        context = pack(chosen)
        logger.info("检索候选=%d 选中=%d 上下文字符=%d", len(results), len(chosen), len(context))
        return {"retrieved_context": context}
    except Exception as exc:
        logger.warning("检索不可用 (%s)", type(exc).__name__)
        return {"retrieved_context": ""}
