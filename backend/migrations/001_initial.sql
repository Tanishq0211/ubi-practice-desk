CREATE TABLE users (
    id text PRIMARY KEY, email text NOT NULL UNIQUE, name text NOT NULL, password_hash text NOT NULL
);
CREATE TABLE sessions (
    digest bytea PRIMARY KEY, user_id text NOT NULL REFERENCES users ON DELETE CASCADE,
    expires_at timestamptz NOT NULL
);
CREATE INDEX session_expiry ON sessions(expires_at);
CREATE TABLE firms (
    id text PRIMARY KEY, name text NOT NULL, last_claimed timestamptz NOT NULL DEFAULT '-infinity'
);
CREATE TABLE firms_users (
    firm_id text REFERENCES firms, user_id text REFERENCES users,
    role text NOT NULL CHECK (role IN ('owner', 'admin', 'accountant', 'client')),
    PRIMARY KEY (firm_id, user_id)
);
CREATE TABLE clients (
    firm_id text REFERENCES firms, id text NOT NULL, name text NOT NULL,
    index_version bigint NOT NULL DEFAULT 0,
    PRIMARY KEY (firm_id, id), UNIQUE (firm_id, name)
);
CREATE TABLE clients_users (
    firm_id text, client_id text, user_id text,
    PRIMARY KEY (firm_id, client_id, user_id),
    FOREIGN KEY (firm_id, client_id) REFERENCES clients ON DELETE CASCADE,
    FOREIGN KEY (firm_id, user_id) REFERENCES firms_users ON DELETE CASCADE
);
CREATE TABLE documents (
    firm_id text NOT NULL, client_id text NOT NULL, id text PRIMARY KEY,
    name text NOT NULL, mime text NOT NULL, sha256 bytea NOT NULL, size_bytes integer NOT NULL,
    source bytea, object_key text,
    status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','processing','ready','failed')),
    stage text NOT NULL DEFAULT 'validation', error text, attempts integer NOT NULL DEFAULT 0,
    next_run timestamptz NOT NULL DEFAULT now(), lease_until timestamptz, lease_token text,
    created_at timestamptz NOT NULL DEFAULT now(), ready_at timestamptz,
    page_count integer, extraction jsonb,
    FOREIGN KEY (firm_id, client_id) REFERENCES clients,
    UNIQUE (firm_id, client_id, sha256), UNIQUE (firm_id, client_id, id),
    CHECK ((source IS NULL) <> (object_key IS NULL))
);
CREATE INDEX docs_queue ON documents(next_run) WHERE status = 'queued';
CREATE INDEX docs_leased ON documents(lease_until) WHERE status = 'processing';
CREATE INDEX docs_client ON documents(firm_id, client_id, created_at);
CREATE TABLE chunks (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    firm_id text NOT NULL, client_id text NOT NULL, document_id text NOT NULL,
    page integer NOT NULL CHECK (page > 0), text text NOT NULL, context text NOT NULL,
    kind text NOT NULL, bbox jsonb, value jsonb,
    terms tsvector GENERATED ALWAYS AS (
        setweight(to_tsvector('simple'::regconfig, text), 'A') ||
        setweight(to_tsvector('simple'::regconfig, context), 'C')
    ) STORED,
    FOREIGN KEY (firm_id, client_id, document_id) REFERENCES documents(firm_id, client_id, id) ON DELETE CASCADE
);
CREATE INDEX chunks_scope ON chunks(firm_id, client_id, document_id);
CREATE INDEX chunks_fts ON chunks USING gin(terms);
CREATE TABLE conversations (
    id text PRIMARY KEY, firm_id text NOT NULL, client_id text NOT NULL, user_id text REFERENCES users,
    document_id text, query text NOT NULL, result jsonb NOT NULL, cache text NOT NULL,
    milliseconds double precision NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (firm_id, client_id) REFERENCES clients,
    FOREIGN KEY (firm_id, client_id, document_id) REFERENCES documents(firm_id, client_id, id)
);
CREATE INDEX conversation_scope ON conversations(firm_id, client_id, user_id, created_at DESC);
CREATE TABLE rate_limits (
    key text PRIMARY KEY, count integer NOT NULL, expires_at timestamptz NOT NULL
);
