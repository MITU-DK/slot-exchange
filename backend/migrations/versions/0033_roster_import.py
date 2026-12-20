"""Give campus roster imports a separate permission and durable retry IDs."""
from alembic import op

revision = "0033_roster_import"
down_revision = "0032_matching_policy"


def upgrade():
    op.execute("""
        ALTER TABLE integration_keys DROP CONSTRAINT integration_keys_scope_check,
          ADD CONSTRAINT integration_keys_scope_check
          CHECK (scope IN ('rounds:read','reports:read','rosters:write'));
        CREATE TABLE roster_imports (
            organization_id uuid NOT NULL REFERENCES organizations(id),
            external_id uuid NOT NULL,
            payload_hash bytea NOT NULL,
            round_id uuid NOT NULL REFERENCES rounds(id),
            PRIMARY KEY (organization_id, external_id)
        )
    """)


def downgrade():
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM roster_imports) THEN
                RAISE EXCEPTION 'Downgrade would lose campus import IDs';
            END IF;
        END $$;
        DROP TABLE roster_imports;
        ALTER TABLE integration_keys DROP CONSTRAINT integration_keys_scope_check,
          ADD CONSTRAINT integration_keys_scope_check CHECK (scope IN ('rounds:read','reports:read'))
    """)
