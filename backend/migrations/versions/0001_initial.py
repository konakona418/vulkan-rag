"""Initial PostgreSQL schema; frozen independently of application model changes."""

from alembic import op

revision = "0001"
down_revision = None


def upgrade():
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute(
        "CREATE TABLE builds (\n\tid VARCHAR(64) NOT NULL, \n\tstatus VARCHAR(20) NOT NULL, \n\tactive BOOLEAN NOT NULL, \n\tmanifest JSONB NOT NULL, \n\tmodel TEXT NOT NULL, \n\tdimensions INTEGER NOT NULL, \n\tchunk_count INTEGER NOT NULL, \n\tcreated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tPRIMARY KEY (id)\n)"
    )
    op.execute(
        "CREATE TABLE conversations (\n\tid UUID NOT NULL, \n\ttitle VARCHAR(100) NOT NULL, \n\ttarget_version VARCHAR(10) NOT NULL, \n\textensions JSONB NOT NULL, \n\tcreated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tupdated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tPRIMARY KEY (id)\n)"
    )
    op.execute(
        "CREATE TABLE embedding_cache (\n\tkey VARCHAR(64) NOT NULL, \n\tembedding VECTOR NOT NULL, \n\tPRIMARY KEY (key)\n)"
    )
    op.execute(
        "CREATE TABLE chunks (\n\tid VARCHAR(64) NOT NULL, \n\tbuild_id VARCHAR(64) NOT NULL, \n\tprofile TEXT NOT NULL, \n\tordinal INTEGER NOT NULL, \n\tsource VARCHAR(20) NOT NULL, \n\ttitle TEXT NOT NULL, \n\ttext TEXT NOT NULL, \n\tmetadata JSONB NOT NULL, \n\tembedding VECTOR NOT NULL, \n\tPRIMARY KEY (id), \n\tFOREIGN KEY(build_id) REFERENCES builds (id) ON DELETE CASCADE\n)"
    )
    op.execute("CREATE INDEX ix_chunks_build_id ON chunks (build_id)")
    op.execute("CREATE INDEX chunks_profile_ordinal ON chunks (build_id, profile, ordinal)")
    op.execute("CREATE INDEX ix_chunks_profile ON chunks (profile)")
    op.execute(
        "CREATE TABLE messages (\n\tid UUID NOT NULL, \n\tconversation_id UUID NOT NULL, \n\tparent_id UUID, \n\trole VARCHAR(20) NOT NULL, \n\tcontent TEXT NOT NULL, \n\tstatus VARCHAR(30) NOT NULL, \n\tevidence JSONB NOT NULL, \n\tdetails JSONB NOT NULL, \n\tcancel_requested BOOLEAN NOT NULL, \n\tcreated_at TIMESTAMP WITH TIME ZONE DEFAULT clock_timestamp() NOT NULL, \n\tPRIMARY KEY (id), \n\tFOREIGN KEY(conversation_id) REFERENCES conversations (id) ON DELETE CASCADE\n)"
    )
    op.execute("CREATE INDEX ix_messages_conversation_id ON messages (conversation_id)")
    op.execute("CREATE UNIQUE INDEX one_active_build ON builds (active) WHERE active")
    op.execute(
        "CREATE INDEX chunks_search ON chunks USING gin (to_tsvector('english', title || ' ' || text))"
    )
    op.execute(
        "CREATE UNIQUE INDEX one_running_answer ON messages (conversation_id) WHERE role = 'assistant' AND status IN ('retrieving', 'generating')"
    )


def downgrade():
    op.drop_table("messages")
    op.drop_table("chunks")
    op.drop_table("embedding_cache")
    op.drop_table("conversations")
    op.drop_table("builds")
