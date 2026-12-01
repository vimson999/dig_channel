"""Service layer for WeChat Store marketplace selection pool import, filtering, and tagging."""
from datetime import datetime, timezone
import hashlib
import json
import re

from sqlalchemy import asc, case, desc, func, or_
from sqlalchemy.orm import defer, load_only

from models.book_commerce import MarketplaceBatch, MarketplaceItem
from services.book_commerce.ingest import _url
from services.book_commerce.marketplace_tagging import BOOK_CATEGORY_ID, TRACK_ORDER, classify_marketplace_item


VALID_SELECTION_STATUSES = {'inbox', 'candidate', 'testing', 'excluded'}


def _parse_iso_dt(value):
    if not value or not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if dt.tzinfo is not None:
            dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
        return dt
    except ValueError:
        return None


def _to_float(value):
    if value is None or value == '':
        return None
    try:
        num = float(value)
        return num if num == num else None
    except (TypeError, ValueError):
        return None


def _to_int(value):
    if value is None or value == '':
        return None
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return None


def _safe_url(value):
    if not value or not isinstance(value, str):
        return None
    try:
        return _url(value)
    except ValueError:
        return None


def _extract_source_categories(entry):
    cats = []
    seen = set()

    def add(val):
        text = str(val).strip() if val is not None and str(val).strip() != '' else '__all__'
        if text not in seen:
            seen.add(text)
            cats.append(text)

    for raw in (entry.get('categoryIds') or (entry.get('extracted') or {}).get('categoryIds') or []):
        add(raw)
    if not cats:
        for ctx in (entry.get('filterContexts') or []):
            if isinstance(ctx, dict):
                add(ctx.get('categoryId'))
    return cats


def _compact_raw_snapshot(entry, extracted):
    return {
        'seenCount': entry.get('seenCount'),
        'capturedFromEndpoints': entry.get('capturedFromEndpoints') or [],
        'filterContexts': (entry.get('filterContexts') or [])[:6],
        'benefits': extracted.get('benefits') or [],
        'brandFlags': extracted.get('brandFlags') or [],
        'boostCommissionRatePct': extracted.get('boostCommissionRatePct') or 0,
        'boostCommissionYuan': extracted.get('boostCommissionYuan') or 0,
    }


def _payload_digest(payload):
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(raw).hexdigest()


def _item_to_dict(row, *, include_snapshot=True):
    data = {
        'id': row.id,
        'platform': row.platform,
        'spu_id': row.spu_id,
        'title': row.title,
        'short_name': row.short_name,
        'head_image': _safe_url(row.head_image),
        'spu_link': _safe_url(row.spu_link),
        'shop_name': row.shop_name,
        'shop_app_id': row.shop_app_id,
        'price_yuan': row.price_yuan,
        'selling_price_yuan': row.selling_price_yuan,
        'commission_rate_pct': row.commission_rate_pct,
        'commission_yuan': row.commission_yuan,
        'boost_commission_rate_pct': row.boost_commission_rate_pct,
        'boost_commission_yuan': row.boost_commission_yuan,
        'monthly_sales': row.monthly_sales,
        'cumulative_sales': row.cumulative_sales,
        'total_stock': row.total_stock,
        'shop_score': row.shop_score,
        'shop_score_level': row.shop_score_level,
        'shop_score_level_text': row.shop_score_level_text,
        'good_evaluation_rate_pct': row.good_evaluation_rate_pct,
        'number_of_promoters': row.number_of_promoters,
        'return_rate_raw': row.return_rate_raw,
        'has_quality_warning': bool(row.has_quality_warning),
        'quality_warning_tips': row.quality_warning_tips or [],
        'guarantees': row.guarantees or [],
        'performance_labels': row.performance_labels or [],
        'endorsement_labels': row.endorsement_labels or [],
        'source_category_ids': row.source_category_ids or [],
        'primary_track': row.primary_track,
        'track_tags': row.track_tags or [],
        'tag_source': row.tag_source,
        'is_k12_edu': bool(row.is_k12_edu),
        'is_non_book': bool(row.is_non_book),
        'selection_status': row.selection_status,
        'note': row.note,
        'first_captured_at': row.first_captured_at.isoformat() + 'Z' if row.first_captured_at else None,
        'last_captured_at': row.last_captured_at.isoformat() + 'Z' if row.last_captured_at else None,
        'updated_at': row.updated_at.isoformat() + 'Z' if row.updated_at else None,
    }
    if include_snapshot:
        data['raw_snapshot'] = row.raw_snapshot or {}
    return data


def import_marketplace_json(session, payload, *, actor_user_id=None, filename=None, skip_non_books=True):
    """Ingest a wx-store-helper export JSON payload, auto-tagging and upserting by (platform, spu_id)."""
    if not isinstance(payload, dict) or not isinstance(payload.get('items'), list):
        raise ValueError('选品 JSON 格式无效：缺少 items 数组')
    items = payload['items']
    if len(items) > 10000:
        raise ValueError('单次导入最多支持 10000 条商品')

    schema_version = str(payload.get('schemaVersion') or 'unknown')[:64]
    source = str(payload.get('source') or 'store.weixin.qq.com')[:128]
    exported_at = _parse_iso_dt(payload.get('exportedAt'))
    payload_hash = _payload_digest(payload)

    parsed_rows = []
    spu_ids = []
    skipped = 0
    for entry in items:
        if not isinstance(entry, dict):
            skipped += 1
            continue
        extracted = entry.get('extracted') if isinstance(entry.get('extracted'), dict) else entry
        spu_id = str(entry.get('spuId') or extracted.get('spuId') or '').strip()
        title = str(extracted.get('title') or '').strip()
        if not spu_id or not title:
            skipped += 1
            continue
        source_cats = _extract_source_categories(entry)
        tips = [str(t) for t in (extracted.get('qualityWarningTips') or []) if t]
        comm_rate = _to_float(extracted.get('commissionRatePct'))
        good_rate = _to_float(extracted.get('goodEvaluationRatePct'))
        promoters = _to_int(extracted.get('numberOfPromoters'))
        auto_cls = classify_marketplace_item(
            title,
            short_name=extracted.get('shortName'),
            shop_name=extracted.get('shopName'),
            commission_rate_pct=comm_rate,
            has_quality_warning=bool(tips),
            good_evaluation_rate_pct=good_rate,
            number_of_promoters=promoters,
            source_category_ids=source_cats,
        )
        if skip_non_books and auto_cls['is_non_book']:
            skipped += 1
            continue
        parsed_rows.append((spu_id, entry, extracted, source_cats, tips, auto_cls))
        spu_ids.append(spu_id)

    # Close any prior read-only request transaction (e.g. auth lookup) before starting write batch.
    session.commit()

    batch = MarketplaceBatch(
        source=source,
        schema_version=schema_version,
        filename=str(filename)[:255] if filename else None,
        payload_hash=payload_hash,
        actor_user_id=actor_user_id,
        exported_at=exported_at,
        total_items=len(items),
        stats=payload.get('stats') if isinstance(payload.get('stats'), dict) else {},
    )
    session.add(batch)
    session.flush()

    existing_by_spu = {}
    unique_spu_ids = list(dict.fromkeys(spu_ids))
    for i in range(0, len(unique_spu_ids), 80):
        chunk = unique_spu_ids[i:i + 80]
        for row in (
            session.query(MarketplaceItem)
            .options(defer(MarketplaceItem.raw_snapshot))
            .filter(
                MarketplaceItem.platform == 'wechat_store',
                MarketplaceItem.spu_id.in_(chunk),
            )
            .all()
        ):
            existing_by_spu[row.spu_id] = row

    created = 0
    updated = 0
    track_counts = {}
    for idx, (spu_id, entry, extracted, source_cats, tips, auto_cls) in enumerate(parsed_rows, 1):
        first_at = _parse_iso_dt(entry.get('firstCapturedAt'))
        last_at = _parse_iso_dt(entry.get('lastCapturedAt'))
        row = existing_by_spu.get(spu_id)
        if row is None:
            row = MarketplaceItem(platform='wechat_store', spu_id=spu_id, selection_status='inbox')
            session.add(row)
            existing_by_spu[spu_id] = row
            created += 1
            merged_cats = source_cats
        else:
            updated += 1
            existing_cats = list(row.source_category_ids or [])
            merged_cats = list(dict.fromkeys([*existing_cats, *source_cats]))

        row.last_batch_id = batch.id
        row.title = str(extracted.get('title'))[:500]
        row.short_name = str(extracted.get('shortName'))[:255] if extracted.get('shortName') else None
        row.head_image = _safe_url(extracted.get('headImage'))
        row.spu_link = _safe_url(extracted.get('spuLink'))
        row.shop_name = str(extracted.get('shopName'))[:255] if extracted.get('shopName') else None
        row.shop_app_id = str(extracted.get('shopAppId'))[:128] if extracted.get('shopAppId') else None
        row.price_yuan = _to_float(extracted.get('priceYuan'))
        row.selling_price_yuan = _to_float(extracted.get('sellingPriceYuan'))
        row.commission_rate_pct = _to_float(extracted.get('commissionRatePct'))
        row.commission_yuan = _to_float(extracted.get('commissionYuan'))
        row.boost_commission_rate_pct = _to_float(extracted.get('boostCommissionRatePct')) or 0.0
        row.boost_commission_yuan = _to_float(extracted.get('boostCommissionYuan')) or 0.0
        row.monthly_sales = _to_int(extracted.get('monthlySales'))
        row.cumulative_sales = _to_int(extracted.get('cumulativeSales'))
        row.total_stock = _to_int(extracted.get('totalStock'))
        row.shop_score = _to_float(extracted.get('shopScore'))
        row.shop_score_level = _to_int(extracted.get('shopScoreLevel'))
        row.shop_score_level_text = str(extracted.get('shopScoreLevelText'))[:16] if extracted.get('shopScoreLevelText') else None
        row.good_evaluation_rate_pct = _to_float(extracted.get('goodEvaluationRatePct'))
        row.number_of_promoters = _to_int(extracted.get('numberOfPromoters'))
        row.return_rate_raw = _to_int(extracted.get('returnRateRaw'))
        row.has_quality_warning = bool(tips)
        row.quality_warning_tips = tips
        row.guarantees = [str(g) for g in (extracted.get('guarantees') or []) if g]
        row.performance_labels = [str(l) for l in (extracted.get('performanceLabels') or []) if l]
        row.endorsement_labels = [str(l) for l in (extracted.get('endorsementLabels') or []) if l]
        row.source_category_ids = merged_cats
        row.raw_snapshot = _compact_raw_snapshot(entry, extracted)

        if first_at and (row.first_captured_at is None or first_at < row.first_captured_at):
            row.first_captured_at = first_at
        if last_at and (row.last_captured_at is None or last_at > row.last_captured_at):
            row.last_captured_at = last_at

        # Preserve manually or AI-curated classifications when re-importing newer market metrics.
        if row.tag_source not in ('manual', 'ai'):
            row.primary_track = auto_cls['primary_track']
            row.track_tags = auto_cls['track_tags']
            row.tag_source = 'auto_rules'
            row.is_k12_edu = auto_cls['is_k12_edu']
            row.is_non_book = auto_cls['is_non_book']

        track_counts[row.primary_track] = track_counts.get(row.primary_track, 0) + 1
        if idx % 25 == 0:
            session.flush()

    batch.created_items = created
    batch.updated_items = updated
    batch.skipped_items = skipped
    batch.stats = {**(batch.stats or {}), 'track_counts': track_counts}
    session.commit()

    return {
        'batch_id': batch.id,
        'total_items': len(items),
        'created_items': created,
        'updated_items': updated,
        'skipped_items': skipped,
        'track_counts': track_counts,
    }


def _parse_float_arg(args, name, min_val=None, max_val=None):
    raw = (args.get(name) or '').strip()
    if not raw:
        return None
    try:
        val = float(raw)
    except ValueError:
        raise ValueError(f'{name} 参数无效') from None
    if min_val is not None and val < min_val:
        raise ValueError(f'{name} 不能小于 {min_val}')
    if max_val is not None and val > max_val:
        raise ValueError(f'{name} 不能大于 {max_val}')
    return val


def _parse_int_arg(args, name, min_val=None):
    raw = (args.get(name) or '').strip()
    if not raw:
        return None
    try:
        val = int(raw)
    except ValueError:
        raise ValueError(f'{name} 参数无效') from None
    if min_val is not None and val < min_val:
        raise ValueError(f'{name} 不能小于 {min_val}')
    return val


def _bool_arg(args, name, default=False):
    raw = args.get(name)
    if raw is None or raw == '':
        return default
    return str(raw).strip().lower() in ('1', 'true', 'yes', 'on')


def query_marketplace_items(session, args):
    """Query marketplace items with track, commission range, quality, and sorting filters."""
    query = session.query(MarketplaceItem)

    tracks = [t.strip() for t in args.getlist('track') if t and t.strip()]
    if tracks:
        query = query.filter(MarketplaceItem.primary_track.in_(tracks))

    q = (args.get('q') or '').strip()
    if len(q) > 100:
        raise ValueError('搜索词过长')
    if q:
        escaped = q.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
        pattern = f'%{escaped}%'
        query = query.filter(or_(
            MarketplaceItem.title.ilike(pattern, escape='\\'),
            MarketplaceItem.short_name.ilike(pattern, escape='\\'),
            MarketplaceItem.shop_name.ilike(pattern, escape='\\'),
            MarketplaceItem.spu_id == q,
        ))

    if _bool_arg(args, 'books_only', default=True):
        query = query.filter(MarketplaceItem.is_non_book.is_(False))
    if _bool_arg(args, 'exclude_k12', default=False):
        query = query.filter(MarketplaceItem.is_k12_edu.is_(False))
    if _bool_arg(args, 'exclude_warnings', default=False):
        query = query.filter(MarketplaceItem.has_quality_warning.is_(False))

    status = (args.get('status') or 'active').strip()
    if status == 'active':
        query = query.filter(MarketplaceItem.selection_status != 'excluded')
    elif status != 'all':
        if status not in VALID_SELECTION_STATUSES:
            raise ValueError('选品状态无效')
        query = query.filter(MarketplaceItem.selection_status == status)

    min_comm_rate = _parse_float_arg(args, 'min_commission_rate', 0, 100)
    max_comm_rate = _parse_float_arg(args, 'max_commission_rate', 0, 100)
    if min_comm_rate is not None:
        query = query.filter(MarketplaceItem.commission_rate_pct >= min_comm_rate)
    if max_comm_rate is not None:
        query = query.filter(MarketplaceItem.commission_rate_pct <= max_comm_rate)

    min_comm_yuan = _parse_float_arg(args, 'min_commission_yuan', 0)
    max_comm_yuan = _parse_float_arg(args, 'max_commission_yuan', 0)
    if min_comm_yuan is not None:
        query = query.filter(MarketplaceItem.commission_yuan >= min_comm_yuan)
    if max_comm_yuan is not None:
        query = query.filter(MarketplaceItem.commission_yuan <= max_comm_yuan)

    min_price = _parse_float_arg(args, 'min_price', 0)
    max_price = _parse_float_arg(args, 'max_price', 0)
    if min_price is not None:
        query = query.filter(MarketplaceItem.price_yuan >= min_price)
    if max_price is not None:
        query = query.filter(MarketplaceItem.price_yuan <= max_price)

    min_sales = _parse_int_arg(args, 'min_monthly_sales', 0)
    if min_sales is not None:
        query = query.filter(MarketplaceItem.monthly_sales >= min_sales)

    min_shop_score = _parse_float_arg(args, 'min_shop_score', 0, 5)
    if min_shop_score is not None:
        query = query.filter(MarketplaceItem.shop_score >= min_shop_score)

    min_good_rate = _parse_float_arg(args, 'min_good_rate', 0, 100)
    if min_good_rate is not None:
        query = query.filter(MarketplaceItem.good_evaluation_rate_pct >= min_good_rate)

    try:
        page = int(args.get('page', 1))
        page_size = int(args.get('page_size', 24))
    except ValueError:
        raise ValueError('分页参数无效') from None
    if page < 1 or not 1 <= page_size <= 100:
        raise ValueError('分页参数无效')

    sort_key = (args.get('sort') or 'potential').strip()
    potential_score = (
        func.coalesce(MarketplaceItem.commission_yuan, 0.0)
        * case(
            (MarketplaceItem.monthly_sales >= 2000, 2.5),
            (MarketplaceItem.monthly_sales >= 500, 1.8),
            (MarketplaceItem.monthly_sales >= 100, 1.2),
            else_=0.8,
        )
        + func.coalesce(MarketplaceItem.commission_rate_pct, 0.0) * 0.25
        - case((MarketplaceItem.has_quality_warning.is_(True), 30.0), else_=0.0)
    )
    order_map = {
        'potential': (desc(potential_score), desc(MarketplaceItem.monthly_sales).nulls_last(), MarketplaceItem.id),
        'commission_yuan_desc': (desc(MarketplaceItem.commission_yuan).nulls_last(), desc(MarketplaceItem.monthly_sales).nulls_last(), MarketplaceItem.id),
        'commission_rate_desc': (desc(MarketplaceItem.commission_rate_pct).nulls_last(), desc(MarketplaceItem.commission_yuan).nulls_last(), MarketplaceItem.id),
        'monthly_sales_desc': (desc(MarketplaceItem.monthly_sales).nulls_last(), desc(MarketplaceItem.commission_yuan).nulls_last(), MarketplaceItem.id),
        'promoters_asc': (asc(MarketplaceItem.number_of_promoters).nulls_last(), desc(MarketplaceItem.commission_yuan).nulls_last(), MarketplaceItem.id),
        'price_asc': (asc(MarketplaceItem.price_yuan).nulls_last(), desc(MarketplaceItem.commission_rate_pct).nulls_last(), MarketplaceItem.id),
        'updated_desc': (desc(MarketplaceItem.last_captured_at).nulls_last(), desc(MarketplaceItem.updated_at), MarketplaceItem.id),
    }
    if sort_key not in order_map:
        raise ValueError('排序方式无效')

    total = query.count()
    rows = (
        query.options(defer(MarketplaceItem.raw_snapshot))
        .order_by(*order_map[sort_key])
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    return {
        'items': [_item_to_dict(r, include_snapshot=False) for r in rows],
        'total': total,
        'page': page,
        'page_size': page_size,
    }


def get_marketplace_filters(session):
    """Return dynamic track counts, status breakdown, and summary totals in one SQL roundtrip."""
    rows = (
        session.query(
            MarketplaceItem.primary_track,
            MarketplaceItem.selection_status,
            MarketplaceItem.is_non_book,
            func.count(MarketplaceItem.id),
            func.sum(case((MarketplaceItem.commission_rate_pct >= 20, 1), else_=0)),
            func.max(MarketplaceItem.last_captured_at),
        )
        .group_by(
            MarketplaceItem.primary_track,
            MarketplaceItem.selection_status,
            MarketplaceItem.is_non_book,
        )
        .all()
    )
    by_track = {}
    status_counts = {}
    non_book_count = 0
    latest_capture = None
    for track, status, is_non_book, cnt, high_cnt, max_cap in rows:
        cnt_i = int(cnt or 0)
        high_i = int(high_cnt or 0)
        if max_cap and (latest_capture is None or max_cap > latest_capture):
            latest_capture = max_cap
        if is_non_book:
            non_book_count += cnt_i
            continue
        bucket = by_track.setdefault(track, {'count': 0, 'high_comm_count': 0})
        bucket['count'] += cnt_i
        bucket['high_comm_count'] += high_i
        status_counts[status] = status_counts.get(status, 0) + cnt_i

    ordered_tracks = []
    for name in TRACK_ORDER:
        if name in by_track:
            ordered_tracks.append({'name': name, **by_track.pop(name)})
    for name, counts in sorted(by_track.items()):
        ordered_tracks.append({'name': name, **counts})

    total_books = sum(status_counts.values())
    return {
        'tracks': ordered_tracks,
        'status_counts': status_counts,
        'total_books': int(total_books),
        'non_book_count': int(non_book_count),
        'latest_captured_at': latest_capture.isoformat() + 'Z' if latest_capture else None,
    }


def update_marketplace_item(session, item_id, data):
    """Allow manual curation of track, tags, selection status, and notes."""
    row = session.get(MarketplaceItem, item_id)
    if row is None:
        return None
    if not isinstance(data, dict):
        raise ValueError('请求体无效')
    allowed = {'primary_track', 'track_tags', 'selection_status', 'note', 'is_k12_edu'}
    if set(data) - allowed:
        raise ValueError('包含不支持的字段')

    if 'selection_status' in data:
        status = str(data['selection_status'] or '').strip()
        if status not in VALID_SELECTION_STATUSES:
            raise ValueError('选品状态无效')
        row.selection_status = status

    if 'note' in data:
        note = data['note']
        if note is not None and (not isinstance(note, str) or len(note) > 2000):
            raise ValueError('备注长度无效')
        row.note = note.strip() if isinstance(note, str) and note.strip() else None

    if 'is_k12_edu' in data:
        row.is_k12_edu = bool(data['is_k12_edu'])

    if 'primary_track' in data:
        track = str(data['primary_track'] or '').strip()
        if not track or len(track) > 64:
            raise ValueError('赛道名称无效')
        row.primary_track = track
        row.tag_source = 'manual'
        if track == 'K12教辅':
            row.is_k12_edu = True

    if 'track_tags' in data:
        tags = data['track_tags']
        if not isinstance(tags, list) or len(tags) > 20:
            raise ValueError('标签最多 20 项')
        cleaned = []
        for t in tags:
            s = str(t).strip()
            if s and len(s) <= 32 and s not in cleaned:
                cleaned.append(s)
        row.track_tags = cleaned
        if 'primary_track' not in data:
            row.tag_source = 'manual'

    session.commit()
    return _item_to_dict(row)


def apply_marketplace_tags(session, items_payload=None, *, force_rules=False):
    """Apply AI/batch tag updates or re-run auto-rules on non-manual items."""
    if items_payload:
        if not isinstance(items_payload, list) or len(items_payload) > 5000:
            raise ValueError('批量打标最多支持 5000 条')
        updated = 0
        spu_ids = [str(x.get('spu_id') or '').strip() for x in items_payload if isinstance(x, dict) and x.get('spu_id')]
        by_spu = {
            r.spu_id: r for r in session.query(MarketplaceItem).filter(
                MarketplaceItem.platform == 'wechat_store',
                MarketplaceItem.spu_id.in_(spu_ids),
            ).all()
        }
        for entry in items_payload:
            if not isinstance(entry, dict):
                continue
            row = by_spu.get(str(entry.get('spu_id') or '').strip())
            if row is None or (row.tag_source == 'manual' and not force_rules):
                continue
            if entry.get('primary_track'):
                row.primary_track = str(entry['primary_track']).strip()[:64]
            if isinstance(entry.get('track_tags'), list):
                row.track_tags = [str(t).strip()[:32] for t in entry['track_tags'] if str(t).strip()][:20]
            if 'is_k12_edu' in entry:
                row.is_k12_edu = bool(entry['is_k12_edu'])
            if entry.get('note') and not row.note:
                row.note = str(entry['note']).strip()[:2000]
            row.tag_source = 'ai'
            updated += 1
        session.commit()
        return {'updated': updated, 'mode': 'ai_batch'}

    base_q = session.query(MarketplaceItem.id)
    if not force_rules:
        base_q = base_q.filter(MarketplaceItem.tag_source == 'auto_rules')
    target_ids = [row_id for (row_id,) in base_q.order_by(MarketplaceItem.id).all()]
    session.commit()

    updated = 0
    for i in range(0, len(target_ids), 150):
        chunk_ids = target_ids[i:i + 150]
        rows = (
            session.query(MarketplaceItem)
            .options(load_only(
                MarketplaceItem.id,
                MarketplaceItem.title,
                MarketplaceItem.short_name,
                MarketplaceItem.shop_name,
                MarketplaceItem.commission_rate_pct,
                MarketplaceItem.has_quality_warning,
                MarketplaceItem.good_evaluation_rate_pct,
                MarketplaceItem.number_of_promoters,
                MarketplaceItem.source_category_ids,
                MarketplaceItem.primary_track,
                MarketplaceItem.track_tags,
                MarketplaceItem.is_k12_edu,
                MarketplaceItem.is_non_book,
                MarketplaceItem.tag_source,
            ))
            .filter(MarketplaceItem.id.in_(chunk_ids))
            .all()
        )
        changed_in_chunk = 0
        for row in rows:
            cls = classify_marketplace_item(
                row.title,
                short_name=row.short_name,
                shop_name=row.shop_name,
                commission_rate_pct=row.commission_rate_pct,
                has_quality_warning=row.has_quality_warning,
                good_evaluation_rate_pct=row.good_evaluation_rate_pct,
                number_of_promoters=row.number_of_promoters,
                source_category_ids=row.source_category_ids,
            )
            if (
                row.primary_track == cls['primary_track']
                and (row.track_tags or []) == cls['track_tags']
                and bool(row.is_k12_edu) == cls['is_k12_edu']
                and bool(row.is_non_book) == cls['is_non_book']
                and row.tag_source == 'auto_rules'
            ):
                continue
            row.primary_track = cls['primary_track']
            row.track_tags = cls['track_tags']
            row.is_k12_edu = cls['is_k12_edu']
            row.is_non_book = cls['is_non_book']
            row.tag_source = 'auto_rules'
            updated += 1
            changed_in_chunk += 1
        session.commit()
    return {'updated': updated, 'mode': 'auto_rules'}


def list_marketplace_batches(session, page=1, page_size=20):
    query = session.query(MarketplaceBatch).order_by(MarketplaceBatch.received_at.desc(), MarketplaceBatch.id)
    total = query.count()
    rows = query.offset((page - 1) * page_size).limit(page_size).all()
    return {
        'items': [{
            'id': r.id,
            'source': r.source,
            'schema_version': r.schema_version,
            'filename': r.filename,
            'exported_at': r.exported_at.isoformat() + 'Z' if r.exported_at else None,
            'received_at': r.received_at.isoformat() + 'Z' if r.received_at else None,
            'total_items': r.total_items,
            'created_items': r.created_items,
            'updated_items': r.updated_items,
            'skipped_items': r.skipped_items,
            'stats': r.stats or {},
        } for r in rows],
        'total': total,
        'page': page,
        'page_size': page_size,
    }
