"""Unit & API tests for book commerce marketplace selection pool and auto-tagging."""
import io
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import sys

import pytest
from flask import Flask
from sqlalchemy import create_engine, inspect, text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src' / 'backend'))
sys.path.insert(0, str(ROOT / 'scripts' / 'maintenance'))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from models import db
from models.book_commerce import MarketplaceItem, State
from apis.v1.book_commerce import bp
from services.book_commerce.marketplace_tagging import classify_marketplace_item
from migrate_book_commerce import downgrade, upgrade


def sample_wx_store_export():
    return {
        'schemaVersion': 'wx-store-helper.v2',
        'exportMode': 'items_only',
        'exportedAt': '2026-11-24T02:25:02.000Z',
        'source': 'store.weixin.qq.com',
        'stats': {'uniqueItems': 5},
        'items': [
            {
                'spuId': '1001',
                'categoryIds': ['87340'],
                'firstCapturedAt': '2026-11-24T02:20:00.000Z',
                'lastCapturedAt': '2026-11-24T02:21:00.000Z',
                'seenCount': 2,
                'capturedFromEndpoints': ['ecListSelectionSpuItems'],
                'filterContexts': [{'categoryId': '87340', 'sortType': 3}],
                'extracted': {
                    'spuId': '1001',
                    'title': '[官方正版]宋兆普拍拍健康来+保健小妙招全套两册 居家养生书籍',
                    'shortName': '宋兆普拍拍健康来',
                    'headImage': 'https://wst.wxapp.tc.qq.com/book1.jpg',
                    'priceYuan': 88,
                    'sellingPriceYuan': 88,
                    'commissionRatePct': 35,
                    'commissionYuan': 30.8,
                    'monthlySales': 1850,
                    'cumulativeSales': 3200,
                    'totalStock': 500,
                    'shopName': '学海文化图书商城',
                    'shopAppId': 'wx111',
                    'shopScore': 4.83,
                    'shopScoreLevel': 2,
                    'shopScoreLevelText': '高',
                    'guarantees': ['7天无理由'],
                    'performanceLabels': ['7天热卖500件'],
                    'endorsementLabels': [],
                    'goodEvaluationRatePct': 100,
                    'numberOfPromoters': 38,
                    'returnRateRaw': 1,
                    'qualityWarningTips': [],
                },
            },
            {
                'spuId': '1002',
                'categoryIds': ['87340'],
                'firstCapturedAt': '2026-11-24T02:20:00.000Z',
                'lastCapturedAt': '2026-11-24T02:21:00.000Z',
                'extracted': {
                    'spuId': '1002',
                    'title': '一汤一方传承经典智慧家常食材搭配食谱饮食文化常备书',
                    'priceYuan': 39.9,
                    'sellingPriceYuan': 39.9,
                    'commissionRatePct': 1,
                    'commissionYuan': 0.39,
                    'monthlySales': 37960,
                    'shopName': '京联图书',
                    'shopScore': 4.82,
                    'goodEvaluationRatePct': 89.84,
                    'numberOfPromoters': 935,
                    'qualityWarningTips': ['该商品好评率位于行业末尾水平，可能会影响推荐流量。'],
                },
            },
            {
                'spuId': '1003',
                'categoryIds': ['87340'],
                'extracted': {
                    'spuId': '1003',
                    'title': '2026新版初中数学必刷题八年级人教版同步练习',
                    'priceYuan': 45,
                    'commissionRatePct': 25,
                    'commissionYuan': 11.25,
                    'monthlySales': 12000,
                    'shopName': '教辅旗舰店',
                    'shopScore': 4.8,
                    'goodEvaluationRatePct': 98.5,
                    'numberOfPromoters': 400,
                    'qualityWarningTips': [],
                },
            },
            {
                'spuId': '1004',
                'categoryIds': ['87340'],
                'extracted': {
                    'spuId': '1004',
                    'title': '318个管理思维 | 企业管理 | 团队管理',
                    'priceYuan': 86,
                    'commissionRatePct': 40,
                    'commissionYuan': 34.4,
                    'monthlySales': 1549,
                    'shopName': '知本文化',
                    'shopScore': 4.71,
                    'goodEvaluationRatePct': 98.04,
                    'numberOfPromoters': 131,
                    'qualityWarningTips': [],
                },
            },
            {
                'spuId': '9999',
                'categoryIds': ['__all__'],
                'extracted': {
                    'spuId': '9999',
                    'title': '棉拖鞋加厚刺绣秋冬季室内家居防滑保暖拖鞋',
                    'priceYuan': 19.9,
                    'commissionRatePct': 20,
                    'commissionYuan': 3.98,
                    'monthlySales': 55000,
                    'shopName': '家居小店',
                    'shopScore': 4.64,
                },
            },
        ],
    }


@pytest.fixture
def env():
    app = Flask(__name__)
    app.config.update(
        TESTING=True,
        ENABLE_BOOK_COMMERCE=True,
        SQLALCHEMY_DATABASE_URI='sqlite://',
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SECRET_KEY='testing',
    )
    db.init_app(app)
    app.register_blueprint(bp)
    with app.app_context():
        db.create_all()
        db.session.add(State(id=1, input_revision=0, active_rules_version=1, rules_config={}))
        db.session.commit()
        yield app.test_client(), db.session
        db.session.remove()
        db.drop_all()


def test_auto_classifier_separates_health_k12_biz_and_non_book():
    health = classify_marketplace_item(
        '[官方正版]宋兆普拍拍健康来+保健小妙招',
        commission_rate_pct=35,
        good_evaluation_rate_pct=100,
        number_of_promoters=38,
        source_category_ids=['87340'],
    )
    assert health['primary_track'] == '养生中医'
    assert '经络拍打' in health['track_tags']
    assert '达人蓝海' in health['track_tags']
    assert health['is_k12_edu'] is False
    assert health['is_non_book'] is False

    biz = classify_marketplace_item('318个管理思维 | 企业管理 | 团队管理', commission_rate_pct=40, source_category_ids=['87340'])
    assert biz['primary_track'] == '经管职场AI'

    k12 = classify_marketplace_item('2026新版初中数学必刷题八年级人教版', commission_rate_pct=25, source_category_ids=['87340'])
    assert k12['primary_track'] == 'K12教辅'
    assert k12['is_k12_edu'] is True

    zidu = classify_marketplace_item('自渡 允许一切发生的智慧', short_name='《自渡自愈》', commission_rate_pct=26, source_category_ids=['87340'])
    assert zidu['primary_track'] == '心理认知'

    workbuddy = classify_marketplace_item('AI办公搭子：WorkBuddy一键搞定99 职场工作 苏曼 清华大学出版社', commission_rate_pct=20, source_category_ids=['87340'])
    assert workbuddy['primary_track'] == '经管职场AI'

    k12_guoxue = classify_marketplace_item('开心趣学【初中文言文实词漫画笔记】七八九年级', commission_rate_pct=30, source_category_ids=['87340'])
    assert k12_guoxue['primary_track'] == 'K12教辅'

    slipper = classify_marketplace_item('棉拖鞋加厚刺绣保暖', commission_rate_pct=20, source_category_ids=['__all__'])
    assert slipper['is_non_book'] is True
    assert slipper['primary_track'] == '非图书杂项'


def test_marketplace_import_search_commission_filters_and_curation(env):
    client, _ = env
    payload = sample_wx_store_export()
    raw = json.dumps(payload, ensure_ascii=False).encode('utf-8')

    with patch('utils.auth_utils.get_current_user', return_value=SimpleNamespace(id=1, is_admin=True)):
        res = client.post(
            '/api/v1/book-commerce/marketplace/import',
            data={'file': (io.BytesIO(raw), 'wx-store-books.json'), 'skip_non_books': 'true'},
            content_type='multipart/form-data',
        )
        assert res.status_code == 200
        data = res.get_json()['data']
        assert data['created_items'] == 4
        assert data['skipped_items'] == 1

        # Verify health + commission >= 20 filter solves Tencent UI limitation
        res_health = client.get('/api/v1/book-commerce/marketplace/items?track=养生中医&min_commission_rate=20&exclude_warnings=true')
        assert res_health.status_code == 200
        items = res_health.get_json()['data']['items']
        assert len(items) == 1
        assert items[0]['spu_id'] == '1001'
        assert items[0]['commission_yuan'] == 30.8

        # Verify exclude_k12 + min_commission_yuan filter
        res_high = client.get('/api/v1/book-commerce/marketplace/items?exclude_k12=true&min_commission_yuan=30&sort=commission_yuan_desc')
        high_items = res_high.get_json()['data']['items']
        assert [x['spu_id'] for x in high_items] == ['1004', '1001']

        # Curate item manually and re-import overlapping JSON -> manual tag & candidate status must survive!
        item_id = items[0]['id']
        patch_res = client.patch(
            f'/api/v1/book-commerce/marketplace/items/{item_id}',
            json={'selection_status': 'candidate', 'primary_track': '养生中医', 'note': '晓山青首轮备选'},
        )
        assert patch_res.status_code == 200
        assert patch_res.get_json()['data']['selection_status'] == 'candidate'

        # Re-import updated sales
        payload['items'][0]['extracted']['monthlySales'] = 2400
        res2 = client.post(
            '/api/v1/book-commerce/marketplace/import',
            json={'payload': payload, 'skip_non_books': True},
        )
        assert res2.status_code == 200
        assert res2.get_json()['data']['updated_items'] == 4

        refreshed = client.get('/api/v1/book-commerce/marketplace/items?status=candidate').get_json()['data']['items']
        assert len(refreshed) == 1
        assert refreshed[0]['monthly_sales'] == 2400
        assert refreshed[0]['note'] == '晓山青首轮备选'
        assert refreshed[0]['tag_source'] == 'manual'


def test_marketplace_non_admin_cannot_mutate(env):
    client, _ = env
    with patch('utils.auth_utils.get_current_user', return_value=SimpleNamespace(id=2, is_admin=False)):
        res = client.post('/api/v1/book-commerce/marketplace/import', json={'payload': sample_wx_store_export()})
        assert res.status_code == 403
        res_retag = client.post('/api/v1/book-commerce/marketplace/retag', json={})
        assert res_retag.status_code == 403


def test_marketplace_migration_metadata_matches_and_protects_data(tmp_path):
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    engine = create_engine('sqlite:///' + str(tmp_path / 'mkt.db'))
    with engine.begin() as conn:
        conn.execute(text('CREATE TABLE users (id INTEGER PRIMARY KEY)'))
    upgrade(engine)
    with engine.begin() as conn:
        ctx = MigrationContext.configure(
            conn,
            opts={
                'include_object': lambda obj, name, type_, reflected, compare_to: (name.startswith('bc_') if type_ == 'table' else True),
                'compare_type': True,
            },
        )
        assert compare_metadata(ctx, db.metadata) == []
        conn.execute(text(
            "INSERT INTO bc_marketplace_items (id, platform, spu_id, title, boost_commission_rate_pct, boost_commission_yuan, "
            "has_quality_warning, quality_warning_tips, guarantees, performance_labels, endorsement_labels, source_category_ids, "
            "primary_track, track_tags, tag_source, is_k12_edu, is_non_book, selection_status, created_at, updated_at) "
            "VALUES ('m1','wechat_store','s1','测试书',0,0,0,'[]','[]','[]','[]','[]','养生中医','[]','auto_rules',0,0,'inbox','2026-11-24','2026-11-24')"
        ))
    with pytest.raises(RuntimeError, match='数据'):
        downgrade(engine)
    assert 'bc_marketplace_items' in inspect(engine).get_table_names()
    engine.dispose()
