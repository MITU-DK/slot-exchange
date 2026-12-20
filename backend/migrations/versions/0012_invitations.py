"""Bind organization invitations to a verified institutional address."""

from alembic import op

revision = "0012_invitations"
down_revision = "0011_organizations"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE organization_invitations (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL REFERENCES organizations(id),
            email varchar(254) NOT NULL CHECK (email = lower(email)),
            invited_by text NOT NULL,
            expires_at timestamptz NOT NULL DEFAULT (statement_timestamp() + interval '7 days'),
            revoked_at timestamptz,
            accepted_by text,
            accepted_at timestamptz,
            CHECK ((accepted_by IS NULL) = (accepted_at IS NULL)),
            CHECK (accepted_at IS NULL OR revoked_at IS NULL)
        )
    """)
    op.execute("""
        CREATE UNIQUE INDEX open_invitation ON organization_invitations (organization_id, email)
        WHERE accepted_at IS NULL AND revoked_at IS NULL
    """)
    op.execute("""
        CREATE INDEX invitation_inbox ON organization_invitations (email, expires_at)
        WHERE accepted_at IS NULL AND revoked_at IS NULL
    """)


def downgrade() -> None:
    op.drop_table("organization_invitations")
