"""Add marketplace selection-square tables for book picking, auto-tagging, and commission search."""
from alembic import op
import sqlalchemy as sa


revision = 'bc_20261124_01'
down_revision = 'bc_20261118_02'
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if inspector.has_table('bc_marketplace_batches') or inspector.has_table('bc_marketplace_items'):
        raise RuntimeError('选品广场表已存在，但迁移版本未记录；请先核对数据库状态')

    op.create_table(
        'bc_marketplace_batches',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('source', sa.String(length=128), nullable=False),
        sa.Column('schema_version', sa.String(length=64), nullable=False),
        sa.Column('filename', sa.String(length=255), nullable=True),
        sa.Column('payload_hash', sa.String(length=64), nullable=False),
        sa.Column('actor_user_id', sa.Integer(), nullable=True),
        sa.Column('exported_at', sa.DateTime(), nullable=True),
        sa.Column('received_at', sa.DateTime(), nullable=False),
        sa.Column('total_items', sa.Integer(), nullable=False),
        sa.Column('created_items', sa.Integer(), nullable=False),
        sa.Column('updated_items', sa.Integer(), nullable=False),
        sa.Column('skipped_items', sa.Integer(), nullable=False),
        sa.Column('stats', sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(['actor_user_id'], ['users.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_bc_marketplace_batches_received', 'bc_marketplace_batches', ['received_at', 'id'], unique=False)

    op.create_table(
        'bc_marketplace_items',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('platform', sa.String(length=32), nullable=False),
        sa.Column('spu_id', sa.String(length=64), nullable=False),
        sa.Column('last_batch_id', sa.String(length=36), nullable=True),
        sa.Column('title', sa.String(length=500), nullable=False),
        sa.Column('short_name', sa.String(length=255), nullable=True),
        sa.Column('head_image', sa.Text(), nullable=True),
        sa.Column('spu_link', sa.Text(), nullable=True),
        sa.Column('shop_name', sa.String(length=255), nullable=True),
        sa.Column('shop_app_id', sa.String(length=128), nullable=True),
        sa.Column('price_yuan', sa.Float(), nullable=True),
        sa.Column('selling_price_yuan', sa.Float(), nullable=True),
        sa.Column('commission_rate_pct', sa.Float(), nullable=True),
        sa.Column('commission_yuan', sa.Float(), nullable=True),
        sa.Column('boost_commission_rate_pct', sa.Float(), nullable=False),
        sa.Column('boost_commission_yuan', sa.Float(), nullable=False),
        sa.Column('monthly_sales', sa.BigInteger(), nullable=True),
        sa.Column('cumulative_sales', sa.BigInteger(), nullable=True),
        sa.Column('total_stock', sa.BigInteger(), nullable=True),
        sa.Column('shop_score', sa.Float(), nullable=True),
        sa.Column('shop_score_level', sa.Integer(), nullable=True),
        sa.Column('shop_score_level_text', sa.String(length=16), nullable=True),
        sa.Column('good_evaluation_rate_pct', sa.Float(), nullable=True),
        sa.Column('number_of_promoters', sa.BigInteger(), nullable=True),
        sa.Column('return_rate_raw', sa.Integer(), nullable=True),
        sa.Column('has_quality_warning', sa.Boolean(), nullable=False),
        sa.Column('quality_warning_tips', sa.JSON(), nullable=False),
        sa.Column('guarantees', sa.JSON(), nullable=False),
        sa.Column('performance_labels', sa.JSON(), nullable=False),
        sa.Column('endorsement_labels', sa.JSON(), nullable=False),
        sa.Column('source_category_ids', sa.JSON(), nullable=False),
        sa.Column('primary_track', sa.String(length=64), nullable=False),
        sa.Column('track_tags', sa.JSON(), nullable=False),
        sa.Column('tag_source', sa.String(length=32), nullable=False),
        sa.Column('is_k12_edu', sa.Boolean(), nullable=False),
        sa.Column('is_non_book', sa.Boolean(), nullable=False),
        sa.Column('selection_status', sa.String(length=24), nullable=False),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('raw_snapshot', sa.JSON(), nullable=True),
        sa.Column('first_captured_at', sa.DateTime(), nullable=True),
        sa.Column('last_captured_at', sa.DateTime(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.CheckConstraint("selection_status IN ('inbox','candidate','testing','excluded')", name='ck_bc_marketplace_selection_status'),
        sa.CheckConstraint("tag_source IN ('auto_rules','ai','manual')", name='ck_bc_marketplace_tag_source'),
        sa.ForeignKeyConstraint(['last_batch_id'], ['bc_marketplace_batches.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('platform', 'spu_id', name='uq_bc_marketplace_platform_spu'),
    )
    op.create_index('ix_bc_marketplace_track_comm', 'bc_marketplace_items', ['primary_track', 'commission_rate_pct', 'monthly_sales'], unique=False)
    op.create_index('ix_bc_marketplace_filter_flags', 'bc_marketplace_items', ['is_non_book', 'is_k12_edu', 'has_quality_warning', 'selection_status'], unique=False)
    op.create_index('ix_bc_marketplace_comm_yuan', 'bc_marketplace_items', ['commission_yuan', 'commission_rate_pct'], unique=False)


def downgrade():
    # Check all tables protected by preceding revisions before dropping any table (SQLite DDL safety).
    bind = op.get_bind()
    for name in ('bc_marketplace_items', 'bc_marketplace_batches', 'bc_categories', 'bc_account_categories',
                 'bc_accounts', 'bc_books', 'bc_listings', 'bc_account_listings', 'bc_videos',
                 'bc_video_listing_links', 'bc_ingest_batches', 'bc_observations', 'bc_daily_metrics',
                 'bc_analysis_runs', 'bc_recommendations', 'bc_candidate_decisions'):
        if bind.execute(sa.text('SELECT 1 FROM ' + name + ' LIMIT 1')).first():
            raise RuntimeError('已有图书带货数据，禁止自动删除')
    states = bind.execute(sa.text('SELECT id, input_revision, active_rules_version, published_run_id, rules_config FROM bc_state')).all()
    if len(states) != 1:
        raise RuntimeError('图书带货状态异常，禁止自动删除')
    state = states[0]
    try:
        config = __import__('json').loads(state[4]) if isinstance(state[4], str) else state[4]
    except (TypeError, ValueError):
        raise RuntimeError('图书带货状态异常，禁止自动删除') from None
    if state[0] != 1 or state[1] != 0 or state[2] != 1 or state[3] is not None or config != {}:
        raise RuntimeError('已有图书带货数据，禁止自动删除')

    op.drop_index('ix_bc_marketplace_comm_yuan', table_name='bc_marketplace_items')
    op.drop_index('ix_bc_marketplace_filter_flags', table_name='bc_marketplace_items')
    op.drop_index('ix_bc_marketplace_track_comm', table_name='bc_marketplace_items')
    op.drop_table('bc_marketplace_items')
    op.drop_index('ix_bc_marketplace_batches_received', table_name='bc_marketplace_batches')
    op.drop_table('bc_marketplace_batches')
