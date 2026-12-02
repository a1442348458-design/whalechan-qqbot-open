"""极简剧本检索（RAG-lite）：把剧本长文本切块，按与玩家行动的词元重叠度返回最相关的 top-k 片段。

说明：上游 TRPG-AI-DM 使用 BGE-M3 稠密向量 + TF-IDF + BM25 三路融合 + reranker 重排；
本插件面向 QQ 群、零外部依赖，采用「字符/词元 TF-IDF-lite」做轻量检索——仅在剧本自定义
规则文本较长（超过阈值）时启用，只注入与当前行动相关的片段，避免把整段长文塞进上下文。
"""

import math
import re
from collections import Counter

# 词元：英文/数字成词，中文按单字
_TOKEN_RE = re.compile(r"[a-zA-Z0-9]+|[\u4e00-\u9fff]")
# 文本块：按空行分段
_CHUNK_SPLIT_RE = re.compile(r"\n\s*\n+")


def _tokens(text: str) -> list[str]:
    """中文按单字、英文/数字按词切分并小写。"""
    return [t.lower() for t in _TOKEN_RE.findall(text or "")]


def split_chunks(text: str, max_chunk: int = 400) -> list[str]:
    """按空行切段；超长段落再按长度硬切。返回文本块列表。"""
    chunks: list[str] = []
    for para in _CHUNK_SPLIT_RE.split(text or ""):
        para = para.strip()
        if not para:
            continue
        if len(para) <= max_chunk:
            chunks.append(para)
            continue
        for i in range(0, len(para), max_chunk):
            chunks.append(para[i : i + max_chunk])
    return chunks


def retrieve(text: str, query: str, k: int = 3, max_chunk: int = 400) -> list[str]:
    """返回与 query 最相关的至多 k 个文本块（TF-IDF-lite 打分，降序）。

    文本块数 <= k 时直接全量返回（无需检索）；query 为空时返回前 k 块。
    """
    chunks = split_chunks(text, max_chunk)
    if len(chunks) <= k:
        return chunks
    q_tokens = Counter(_tokens(query))
    if not q_tokens:
        return chunks[:k]

    df: Counter[str] = Counter()
    chunk_token_sets: list[set[str]] = []
    for c in chunks:
        toks = set(_tokens(c))
        chunk_token_sets.append(toks)
        for t in toks:
            df[t] += 1

    n = len(chunks)
    scored: list[tuple[float, int]] = []
    for i, toks in enumerate(chunk_token_sets):
        score = 0.0
        for tok, qf in q_tokens.items():
            if tok in toks:
                idf = math.log((1 + n) / (1 + df[tok])) + 1.0
                score += qf * idf
        scored.append((score, i))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [chunks[i] for _, i in scored[:k]]
