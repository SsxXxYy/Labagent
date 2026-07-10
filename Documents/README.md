# LabAgent 知识库

把文档文件放这里，Agent 就能检索到。

**支持格式**: `.txt` `.md` `.json` `.csv` `.pdf` `.docx` `.html`

## 更新索引

放新文件后，对 Agent 说 **"更新知识库"**，增量索引（只处理新文件，跳过已索引的）。

手动运行：

```bash
cd Script && python -c "from rag_tools import ingest_documents; print(ingest_documents())"
```

## 检索

直接问 Agent 问题，它会自动搜索本地知识库，用自己的话整合回答。

## 存储

- 源文件：`Documents/`
- 向量索引：`Chroma/`（项目根目录）
- 模型缓存：`Models/`
