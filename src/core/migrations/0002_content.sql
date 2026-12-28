-- 公开对象由 UUID 寻址，内部联接使用整数。延迟父键检查允许删除时先腾出同级名称。
CREATE TABLE categories (
    id INTEGER PRIMARY KEY, uuid TEXT NOT NULL UNIQUE,
    parent_id INTEGER REFERENCES categories(id) DEFERRABLE INITIALLY DEFERRED,
    name TEXT NOT NULL, name_key TEXT NOT NULL, position INTEGER NOT NULL CHECK(position >= 0),
    UNIQUE(parent_id, name_key)
) STRICT;
CREATE UNIQUE INDEX root_names ON categories(name_key) WHERE parent_id IS NULL;
CREATE INDEX sibling_order ON categories(parent_id, position, id);

CREATE TABLE documents (
    id INTEGER PRIMARY KEY, uuid TEXT NOT NULL UNIQUE,
    category_id INTEGER REFERENCES categories(id) ON DELETE SET NULL,
    title TEXT NOT NULL, title_sort_key TEXT NOT NULL,
    body_md TEXT NOT NULL, body_sha256 TEXT NOT NULL CHECK(length(body_sha256) = 64),
    summary TEXT NOT NULL, import_fingerprint TEXT,
    revision INTEGER NOT NULL CHECK(revision > 0),
    favorite INTEGER NOT NULL DEFAULT 0 CHECK(favorite IN (0,1)),
    created_at INTEGER NOT NULL, modified_at INTEGER NOT NULL,
    last_read_at INTEGER, deleted_at INTEGER
) STRICT;
CREATE INDEX document_hash ON documents(body_sha256);
CREATE INDEX document_import ON documents(import_fingerprint);
CREATE INDEX document_category ON documents(category_id, deleted_at);
CREATE INDEX document_modified ON documents(deleted_at, modified_at DESC, id);
CREATE INDEX document_created ON documents(deleted_at, created_at DESC, id);
CREATE INDEX document_read ON documents(deleted_at, last_read_at DESC, id);
CREATE INDEX document_title ON documents(deleted_at, title_sort_key, id);

CREATE TABLE tags (
    id INTEGER PRIMARY KEY, uuid TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL, name_key TEXT NOT NULL UNIQUE
) STRICT;
CREATE TABLE document_tags (
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    PRIMARY KEY(document_id, tag_id)
) STRICT;
CREATE INDEX tag_documents ON document_tags(tag_id, document_id);

-- 与库 schema 分开版本管理，未设置的字段由读取服务回退。
CREATE TABLE library_settings (
    singleton INTEGER PRIMARY KEY CHECK(singleton = 1),
    version INTEGER NOT NULL, settings TEXT NOT NULL CHECK(json_valid(settings))
) STRICT;
INSERT INTO library_settings VALUES (1, 1, '{}');

-- 无活动重建时此表为空，追补行不能随文档级联删除。
CREATE TABLE search_rebuild (
    singleton INTEGER PRIMARY KEY CHECK(singleton = 1), rebuild_id TEXT NOT NULL
) STRICT;
CREATE TABLE search_rebuild_changes (
    rebuild_id TEXT NOT NULL, document_id INTEGER NOT NULL, change_epoch INTEGER NOT NULL,
    PRIMARY KEY(rebuild_id, document_id)
) STRICT;
