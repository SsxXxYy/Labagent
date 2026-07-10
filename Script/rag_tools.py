"""RAG 工具：文档向量化 + 语义检索。ponytail: Chroma + BGE 本地嵌入，零外部 API。"""
import os

# ponytail: Python 3.13 + Windows 下 tokenizers 并行会卡死
os.environ["TOKENIZERS_PARALLELISM"] = "false"

from langchain.tools import tool
from langchain_community.document_loaders import DirectoryLoader, TextLoader, CSVLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_chroma import Chroma
from langchain_core.embeddings import Embeddings
from sentence_transformers import SentenceTransformer

# ponytail: 可选 loader，没装对应依赖就跳过对应格式
_PDF_LOADER = _DOCX_LOADER = _HTML_LOADER = None
try:
    from langchain_community.document_loaders import PyPDFLoader
    _PDF_LOADER = PyPDFLoader
except ImportError:
    pass
try:
    from langchain_community.document_loaders import Docx2txtLoader
    _DOCX_LOADER = Docx2txtLoader
except ImportError:
    pass
try:
    from langchain_community.document_loaders import BSHTMLLoader
    _HTML_LOADER = BSHTMLLoader
except ImportError:
    pass

# ── 路径 ──
BASE = os.path.dirname(os.path.abspath(__file__))
DOCS_DIR = os.path.join(BASE, "..", "Documents")
CHROMA_DIR = os.path.join(BASE, "..", "Chroma")
MODELS_DIR = os.path.join(BASE, "..", "Models")

# ── 单例 ──
_embedding = None
_vector_store = None

# ponytail: 进度回调，server 注入用于 WebSocket 推送
_progress_messages: list[str] = []


class _BGEZhEmbeddings(Embeddings):
    """ponytail: 直接包 SentenceTransformer，绕过 langchain_huggingface 在 Py3.13 的卡死 bug。"""

    def __init__(self, model_name: str = "BAAI/bge-small-zh-v1.5"):
        self.model = SentenceTransformer(model_name, cache_folder=MODELS_DIR)

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self.model.encode(texts, normalize_embeddings=True).tolist()

    def embed_query(self, text: str) -> list[float]:
        return self.model.encode(text, normalize_embeddings=True).tolist()


def _get_embedding():
    global _embedding
    if _embedding is None:
        _embedding = _BGEZhEmbeddings()
    return _embedding


def _load_documents():
    """从 Documents/ 加载所有支持的文档格式。ponytail: 都加上，缺依赖就跳过对应格式。"""
    os.makedirs(DOCS_DIR, exist_ok=True)
    docs = []

    # txt / md / json / csv — 无额外依赖
    for glob_pattern, loader_cls, kwargs in [
        ("**/*.txt", TextLoader, {"encoding": "utf-8"}),
        ("**/*.md", TextLoader, {"encoding": "utf-8"}),
        ("**/*.json", TextLoader, {"encoding": "utf-8"}),
        ("**/*.csv", CSVLoader, {}),
    ]:
        loader = DirectoryLoader(DOCS_DIR, glob=glob_pattern, loader_cls=loader_cls, loader_kwargs=kwargs, silent_errors=True)
        docs.extend(loader.load())

    # pdf — 需要 pypdf
    if _PDF_LOADER:
        loader = DirectoryLoader(DOCS_DIR, glob="**/*.pdf", loader_cls=_PDF_LOADER, silent_errors=True)
        docs.extend(loader.load())

    # docx — 需要 docx2txt
    if _DOCX_LOADER:
        loader = DirectoryLoader(DOCS_DIR, glob="**/*.docx", loader_cls=_DOCX_LOADER, silent_errors=True)
        docs.extend(loader.load())

    # html — 需要 beautifulsoup4
    if _HTML_LOADER:
        loader = DirectoryLoader(DOCS_DIR, glob="**/*.html", loader_cls=_HTML_LOADER, silent_errors=True)
        docs.extend(loader.load())

    return docs


# ── 公开 API ──


def _report(msg: str):
    """ponytail: 进度记录，server 可从此列表消费。"""
    _progress_messages.append(msg)


def drain_progress() -> list[str]:
    """取出并清空进度消息。"""
    global _progress_messages
    msgs = _progress_messages[:]
    _progress_messages.clear()
    return msgs


def ingest_documents():
    """增量更新向量索引。只向量化新文件，跳过已索引的。"""
    _progress_messages.clear()
    _report("正在加载文档...")
    raw = _load_documents()
    if not raw:
        return 0

    # 收集已索引的文件路径
    store = get_vector_store()
    existing: set[str] = set()
    if store._collection.count() > 0:
        all_meta = store._collection.get(include=["metadatas"])
        for meta in (all_meta.get("metadatas") or []):
            src = meta.get("source", "")
            if src:
                existing.add(os.path.abspath(src))

    # 过滤出新文件
    new_docs = [d for d in raw if os.path.abspath(d.metadata.get("source", "")) not in existing]
    skipped = len(raw) - len(new_docs)
    if not new_docs:
        _report(f"没有新文档需要索引（{len(raw)} 个文件均已索引）")
        return 0

    _report(f"发现 {len(raw)} 个文件，{len(new_docs)} 个新文件" + (f"，跳过 {skipped} 个已索引" if skipped else ""))
    _report("正在切片...")
    splitter = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=200)
    chunks = splitter.split_documents(new_docs)
    _report(f"切片完成（{len(chunks)} 块），正在向量化（CPU，请耐心等待）...")
    store.add_documents(chunks)
    _report(f"写入 Chroma 索引完成，新增 {len(chunks)} 块")
    return len(chunks)


def get_vector_store():
    """获取向量存储（懒加载已有索引）。"""
    global _vector_store
    if _vector_store is None:
        _vector_store = Chroma(
            persist_directory=CHROMA_DIR,
            embedding_function=_get_embedding(),
            collection_name="lab_docs",
        )
    return _vector_store


@tool
def update_knowledge_base() -> str:
    """更新知识库。读取 Documents/ 文件夹中的所有 .txt/.md 文件，重新切片并向量化存入 Chroma 索引。有新文档时调用此工具更新。返回索引的文档块数量。"""
    n = ingest_documents()
    if n == 0:
        return "Documents/ 文件夹为空，未找到支持的文件（.txt/.md/.json/.csv/.pdf/.docx/.html）。请先将文档放入该文件夹后再更新。"
    return f"知识库已更新，共索引 {n} 个文档块。"


@tool
def search_documents(query: str) -> str:
    """搜索本地知识库。query: 搜索查询（关键词或自然语言问题）。返回最相关的文档片段及来源文件。"""
    try:
        store = get_vector_store()
        if store._collection.count() == 0:
            return "知识库为空。请先将文档放入 Documents/ 文件夹，然后运行 ingest_documents() 建立索引。"
        docs = store.similarity_search(query, k=4)
        lines = []
        for i, d in enumerate(docs, 1):
            lines.append(d.page_content)
        return "\n\n---\n\n".join(lines)
    except Exception as e:
        return f"搜索文档失败：{e}"
