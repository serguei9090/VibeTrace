-- Concurrency and performance pragmas
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;
PRAGMA busy_timeout = 30000;
PRAGMA foreign_keys = ON;

-- Files tracking for incremental content-hash indexing
CREATE TABLE IF NOT EXISTS indexed_files (
    file_path TEXT PRIMARY KEY,
    content_hash TEXT NOT NULL,
    updated_at INTEGER NOT NULL
);

-- Represents "Entities" (Functions, Classes, Variables, Methods)
CREATE TABLE IF NOT EXISTS nodes (
    id TEXT PRIMARY KEY,           -- Unique hash of file_path + qualified_name
    name TEXT NOT NULL,
    qualified_name TEXT NOT NULL,  -- e.g. 'ClassName.method_name' or 'function_name'
    parent_id TEXT,                -- Enclosing class or module node ID
    kind TEXT,                     -- Flexible: 'function', 'class', 'struct', 'trait', 'impl', 'variable', 'module', 'method', 'interface'
    file_path TEXT NOT NULL,
    start_line INTEGER,
    end_line INTEGER,
    signature TEXT,                -- The code signature for quick reference
    docstring TEXT,                -- Extracted comments for semantic context
    decorators TEXT,               -- JSON list of decorators (e.g. ["@mcp.tool"])
    visibility TEXT,               -- 'public', 'private', 'protected', 'exported'
    centrality REAL DEFAULT 0.0    -- In-degree log-normalized graph centrality score
);

-- Represents "Neural Connections" (Calls, Imports, Inheritance, References)
CREATE TABLE IF NOT EXISTS edges (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    from_node_id TEXT,             -- The caller/user
    to_node_id TEXT,               -- The callee/definition
    relation_type TEXT,            -- 'calls', 'defines', 'inherits', 'references', 'imports', 'implements'
    call_line INTEGER,             -- Exact 1-indexed line number where the call occurs
    confidence TEXT DEFAULT 'exact', -- 'exact' (AST/type resolved) or 'inferred' (2-level heuristic fallback)
    FOREIGN KEY(from_node_id) REFERENCES nodes(id),
    FOREIGN KEY(to_node_id) REFERENCES nodes(id)
);

-- Persistent Cross-File Import Symbol Table (enables transitive re-export & 2-pass linking)
CREATE TABLE IF NOT EXISTS file_imports (
    file_path TEXT NOT NULL,
    local_alias TEXT NOT NULL,
    target_file TEXT NOT NULL,
    target_symbol TEXT NOT NULL,
    PRIMARY KEY (file_path, local_alias)
);
CREATE INDEX IF NOT EXISTS idx_file_imports_file ON file_imports(file_path);

-- Candidate Target Metadata (maps generated target_node_id -> target_file, target_symbol for 2-pass linker)
CREATE TABLE IF NOT EXISTS edge_targets (
    target_id TEXT PRIMARY KEY,
    target_file TEXT NOT NULL,
    target_symbol TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_nodes_file_path ON nodes(file_path);
CREATE INDEX IF NOT EXISTS idx_nodes_name ON nodes(name);
CREATE INDEX IF NOT EXISTS idx_nodes_qualified_name ON nodes(qualified_name);
CREATE INDEX IF NOT EXISTS idx_nodes_kind ON nodes(kind);
CREATE INDEX IF NOT EXISTS idx_nodes_suffix_main ON nodes(id) WHERE LOWER(SUBSTR(name, -5)) = '_main';
CREATE INDEX IF NOT EXISTS idx_nodes_suffix_cli ON nodes(id) WHERE LOWER(SUBSTR(name, -4)) = '_cli';
CREATE INDEX IF NOT EXISTS idx_nodes_lower_name_centrality ON nodes(LOWER(name), centrality DESC);
CREATE INDEX IF NOT EXISTS idx_nodes_lower_qname_centrality ON nodes(LOWER(qualified_name), centrality DESC);
CREATE INDEX IF NOT EXISTS idx_edges_to ON edges(to_node_id);
CREATE INDEX IF NOT EXISTS idx_edges_from_to ON edges(from_node_id, to_node_id);
CREATE INDEX IF NOT EXISTS idx_edges_to_from_rel ON edges(to_node_id, from_node_id, relation_type);
CREATE INDEX IF NOT EXISTS idx_edges_from_to_rel ON edges(from_node_id, to_node_id, relation_type);

-- Full-Text Search Virtual Table (FTS5 BM25, external content backed by nodes)
CREATE VIRTUAL TABLE IF NOT EXISTS nodes_fts USING fts5(
    name,
    qualified_name,
    signature,
    docstring,
    file_path,
    content='nodes',
    content_rowid='rowid'
);

CREATE TRIGGER IF NOT EXISTS nodes_ai AFTER INSERT ON nodes BEGIN
    INSERT INTO nodes_fts(rowid, name, qualified_name, signature, docstring, file_path)
    VALUES (new.rowid, new.name, new.qualified_name, new.signature, new.docstring, new.file_path);
END;

CREATE TRIGGER IF NOT EXISTS nodes_ad AFTER DELETE ON nodes BEGIN
    INSERT INTO nodes_fts(nodes_fts, rowid, name, qualified_name, signature, docstring, file_path)
    VALUES ('delete', old.rowid, old.name, old.qualified_name, old.signature, old.docstring, old.file_path);
END;

CREATE TRIGGER IF NOT EXISTS nodes_au AFTER UPDATE OF name, qualified_name, signature, docstring, file_path ON nodes BEGIN
    INSERT INTO nodes_fts(nodes_fts, rowid, name, qualified_name, signature, docstring, file_path)
    VALUES ('delete', old.rowid, old.name, old.qualified_name, old.signature, old.docstring, old.file_path);
    INSERT INTO nodes_fts(rowid, name, qualified_name, signature, docstring, file_path)
    VALUES (new.rowid, new.name, new.qualified_name, new.signature, new.docstring, new.file_path);
END;

-- Trigram FTS5 Virtual Table for fast AST substring search (external content backed by nodes)
CREATE VIRTUAL TABLE IF NOT EXISTS nodes_ast_trigram USING fts5(
    name,
    qualified_name,
    signature,
    content='nodes',
    content_rowid='rowid',
    tokenize='trigram'
);

CREATE TRIGGER IF NOT EXISTS nodes_trigram_ai AFTER INSERT ON nodes BEGIN
    INSERT INTO nodes_ast_trigram(rowid, name, qualified_name, signature)
    VALUES (new.rowid, new.name, new.qualified_name, new.signature);
END;

CREATE TRIGGER IF NOT EXISTS nodes_trigram_ad AFTER DELETE ON nodes BEGIN
    INSERT INTO nodes_ast_trigram(nodes_ast_trigram, rowid, name, qualified_name, signature)
    VALUES ('delete', old.rowid, old.name, old.qualified_name, old.signature);
END;

CREATE TRIGGER IF NOT EXISTS nodes_trigram_au AFTER UPDATE OF name, qualified_name, signature ON nodes BEGIN
    INSERT INTO nodes_ast_trigram(nodes_ast_trigram, rowid, name, qualified_name, signature)
    VALUES ('delete', old.rowid, old.name, old.qualified_name, old.signature);
    INSERT INTO nodes_ast_trigram(rowid, name, qualified_name, signature)
    VALUES (new.rowid, new.name, new.qualified_name, new.signature);
END;

-- Vector Embeddings Table (EmbeddingGemma 2 256d Matryoshka float32 blobs)
CREATE TABLE IF NOT EXISTS node_embeddings (
    node_id TEXT PRIMARY KEY,
    embedding BLOB NOT NULL,
    dimensions INTEGER NOT NULL DEFAULT 256,
    model_id TEXT NOT NULL,
    FOREIGN KEY(node_id) REFERENCES nodes(id)
);

CREATE INDEX IF NOT EXISTS idx_node_embeddings_model_id ON node_embeddings(model_id);
CREATE INDEX IF NOT EXISTS idx_node_embeddings_model_node ON node_embeddings(model_id, node_id);

-- Indexer Metadata Key-Value Table (Git-SHA delta cache, timestamps)
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Saved Architectural Trace Queries (Map Room bookmarks & named flows)
CREATE TABLE IF NOT EXISTS saved_traces (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    description TEXT,
    from_symbol TEXT NOT NULL,
    to_symbol TEXT NOT NULL,
    max_depth INTEGER DEFAULT 6,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Bi-directional Codebase Symbol <-> Documentation Links
CREATE TABLE IF NOT EXISTS symbol_doc_links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol_id TEXT NOT NULL,
    symbol_name TEXT NOT NULL,
    doc_path TEXT NOT NULL,
    heading TEXT NOT NULL,
    heading_path TEXT NOT NULL,
    start_line INTEGER NOT NULL,
    end_line INTEGER NOT NULL,
    content TEXT NOT NULL,
    token_count INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(symbol_id) REFERENCES nodes(id)
);

CREATE INDEX IF NOT EXISTS idx_sdl_symbol_id ON symbol_doc_links(symbol_id);
CREATE INDEX IF NOT EXISTS idx_sdl_symbol_name ON symbol_doc_links(symbol_name);
CREATE INDEX IF NOT EXISTS idx_sdl_doc_path ON symbol_doc_links(doc_path);

-- Function Taint Contracts Cache
CREATE TABLE IF NOT EXISTS function_taint_contracts (
    symbol_id TEXT PRIMARY KEY,
    contract_json TEXT NOT NULL,
    file_hash TEXT NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ftc_symbol_id ON function_taint_contracts(symbol_id);
CREATE INDEX IF NOT EXISTS idx_nodes_centrality_kind ON nodes(centrality DESC, kind);



